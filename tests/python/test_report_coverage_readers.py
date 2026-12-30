# SPDX-License-Identifier: MIT
"""The coverage readers on real files, against the truth written by hand (#2123).

Every coverage file under ``tests/fixtures/runners`` is read and compared with
the ``expected.json`` of its case: covered and total of each metric. ``HELD``
says by hand which metrics a file of each tool holds, so a reader can neither
drop one nor invent one.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import report_build
import report_coverage as sample
from assertpy import assert_that

RUNNERS = report_build.ROOT / "tests" / "fixtures" / "runners"
ALL_FOUR = "lines branches functions statements"
PY, JACOCO = (
    "lines branches lines_and_branches",
    "lines branches functions instructions",
)
#: Tool and file name: the format, and the metrics such a file can hold.
HELD = {
    ("bats", "cobertura.xml"): ("cobertura", "lines"),
    ("bun-test", "lcov.info"): ("lcov", "lines functions"),
    ("coverage-py", "coverage.json"): ("coverage.py", PY),
    ("coverage-py", "coverage.lcov"): ("lcov", "lines branches functions"),
    ("coverage-py", "coverage.xml"): ("cobertura", "lines branches"),
    ("coverage-py-6", "coverage.json"): ("coverage.py", PY),
    ("coverlet", "cobertura.xml"): ("cobertura", "lines branches"),
    ("dart", "lcov.info"): ("lcov", "lines"),
    ("deno", "lcov.info"): ("lcov", "lines branches functions"),
    ("gcov", "cobertura.xml"): ("cobertura", "lines branches"),
    ("gcov", "lcov.info"): ("lcov", "lines branches functions"),
    ("go", "cover.out"): ("go-cover", "statements"),
    ("go-coverpkg", "cobertura.xml"): ("cobertura", "lines"),
    ("go-coverpkg", "cover.out"): ("go-cover", "statements"),
    ("istanbul-cobertura", "cobertura.xml"): ("cobertura", "lines branches"),
    ("jacoco-gradle", "jacoco.xml"): ("jacoco", JACOCO),
    ("istanbul-maps", "coverage-final.json"): ("istanbul", ALL_FOUR),
    ("jest", "coverage-final.json"): ("istanbul", ALL_FOUR),
    ("jest", "coverage-summary.json"): ("istanbul", ALL_FOUR),
    ("jest", "lcov.info"): ("lcov", "lines branches functions"),
    ("junit-maven", "jacoco.xml"): ("jacoco", JACOCO),
    ("llvm-cov", "cobertura.xml"): ("cobertura", "lines"),
    ("llvm-cov", "lcov.info"): ("lcov", "lines functions"),
    ("node-test", "lcov.info"): ("lcov", "lines branches functions"),
    ("phpunit", "cobertura.xml"): ("cobertura", "lines"),
    ("pytest", "coverage.json"): ("coverage.py", PY),
    ("pytest", "coverage.lcov"): ("lcov", "lines branches functions"),
    ("pytest", "coverage.xml"): ("cobertura", "lines branches"),
    ("simplecov", "cobertura.xml"): ("cobertura", "lines branches"),
    ("vitest", "coverage-final.json"): ("istanbul", ALL_FOUR),
    ("vitest", "coverage-summary.json"): ("istanbul", ALL_FOUR),
    ("vitest", "lcov.info"): ("lcov", "lines branches functions"),
}
#: The tool's own percentage of one metric in one file, digit by digit.
DIGITS = {
    ("bats/passed/cobertura.xml", "lines"): "57.1",
    ("coverlet/passed/cobertura.xml", "lines"): "58.33",
    ("gcov/passed/cobertura.xml", "lines"): "66.66666666666666",
    ("go/passed/cover.out", "statements"): None,
    ("llvm-cov/passed/lcov.info", "lines"): None,
    ("simplecov/passed/cobertura.xml", "lines"): "77.78",
    ("jest/passed/coverage/lcov.info", "lines"): None,
    ("pytest/passed/coverage.json", "lines"): "75.0",
    ("pytest/passed/coverage.json", "lines_and_branches"): "70.0",
    ("pytest/passed/coverage.xml", "branches"): "50",
    ("vitest/passed/coverage/coverage-summary.json", "functions"): "66.66",
}
#: The metrics a file gives as totals and not unit by unit, where it holds them:
#: with these, the files of two shards cannot be merged.
TOTALS_ONLY = {
    ("bun-test", "lcov.info"): "functions",
    ("coverage-py", "coverage.xml"): "branches",
    # One case of a tool: coverage.py credits a branch that it does not list.
    "coverage-py/no-branch/coverage.json": "branches, lines and branches",
    ("coverage-py-6", "coverage.json"): "lines, branches, lines and branches",
    ("coverlet", "cobertura.xml"): "branches",
    ("gcov", "cobertura.xml"): "branches",
    ("istanbul-cobertura", "cobertura.xml"): "branches",
    ("jacoco-gradle", "jacoco.xml"): "branches, instructions",
    ("jest", "coverage-summary.json"): "lines, branches, functions, statements",
    ("junit-maven", "jacoco.xml"): "branches, instructions",
    ("llvm-cov", "lcov.info"): "functions",
    ("pytest", "coverage.xml"): "branches",
    ("simplecov", "cobertura.xml"): "branches",
    ("vitest", "coverage-summary.json"): "lines, branches, functions, statements",
}
#: What a person can do then: a tool with data of its own can merge that.
OWN_DATA = "Merge the tool's own data and hand in one report."
WAY_OUT = {
    # Bun has no data of its own; llvm-cov has.
    "lcov": (
        "Run the tests in one job or hand in the reports one by one; llvm-cov can "
        "merge its own data instead."
    ),
    "istanbul": "Hand in coverage-final.json or lcov.info, which can be merged.",
}
FILES = sorted(
    path
    for path in RUNNERS.glob("*/*/**/*")
    if (path.relative_to(RUNNERS).parts[0], path.name) in HELD
    and "project" not in path.parts
)
IDS = [str(path.relative_to(RUNNERS)) for path in FILES]


def _kind(path: Path) -> tuple[str, str]:
    """Return the tool and the file name, by which the tables are kept."""
    return path.relative_to(RUNNERS).parts[0], path.name


def _read(path: Path, form: Any = None) -> Any:
    """Read one file under its own name."""
    return sample.coverage_read.read([(path.name, path.read_bytes())], form)


def _figures(coverage: Any) -> dict[str, list[int]]:
    """Return covered and total of every metric a coverage holds."""
    return {name: list(found[:2]) for name, found in sample.figures(coverage).items()}


def _truth(path: Path) -> dict[str, list[int]]:
    """Return the figures the truth gives for what a file holds."""
    tool, state = path.relative_to(RUNNERS).parts[:2]
    said = json.loads((RUNNERS / tool / state / "expected.json").read_text("utf-8"))
    known = said["coverage"]
    return {name: known[name] for name in HELD[_kind(path)][1].split() if name in known}


def test_every_measured_case_has_a_file_that_is_read() -> None:
    """No case with coverage in its truth is left without a read file."""
    measured = {
        path.parent.relative_to(RUNNERS)
        for path in RUNNERS.glob("*/*/expected.json")
        if "coverage" in json.loads(path.read_text("utf-8"))
    }
    read = {Path(*path.relative_to(RUNNERS).parts[:2]) for path in FILES}
    assert_that(read).is_equal_to(measured)
    assert_that(len(FILES)).is_greater_than(25)


@pytest.mark.parametrize("path", FILES, ids=IDS)
def test_real_file_gives_the_figures_of_the_run(path: Path) -> None:
    """Format, covered and total are the truth, and no metric is added or lost."""
    coverage = _read(path)
    assert_that(coverage.state).is_equal_to(sample.STATE.MEASURED)
    assert_that(coverage.format).is_equal_to(HELD[_kind(path)][0])
    assert_that(_figures(coverage)).is_equal_to(_truth(path))


@pytest.mark.parametrize("path", FILES, ids=IDS)
def test_the_name_of_a_file_decides_nothing(path: Path) -> None:
    """Renamed, the file reads the same; named as another format, it is refused."""
    read = sample.coverage_read.read
    renamed = read([("report.txt", path.read_bytes())])
    assert_that(_figures(renamed)).is_equal_to(_truth(path))
    formats = sample.coverage_read.Format
    wrong = next(form for form in formats if form != renamed.format)
    refused = _read(path, form=wrong)
    assert_that(refused.state).is_equal_to(sample.STATE.UNREADABLE)
    assert_that(refused.reason).is_equal_to(
        f"{path.name}: this is a {renamed.format} file, not {wrong}"
    )
    assert_that(refused.metrics).is_none()


@pytest.mark.parametrize(("place", "percent"), DIGITS.items(), ids=map(str, DIGITS))
def test_the_tools_own_percentage_keeps_its_digits(
    place: tuple[str, str], percent: str | None
) -> None:
    """A percentage is kept as written; a file without one gets none."""
    found = sample.figures(_read(RUNNERS / place[0]))
    assert_that(found[place[1]][2]).is_equal_to(percent)


@pytest.mark.parametrize("path", FILES, ids=IDS)
def test_two_shards_of_the_same_file_never_add_up(path: Path) -> None:
    """The same file twice is the same coverage, or it is refused: never a sum."""
    twice = sample.coverage_read.read([(path.name, path.read_bytes())] * 2)
    case = str(path.relative_to(RUNNERS))
    lone = TOTALS_ONLY.get(case) or TOTALS_ONLY.get(_kind(path), "")
    if not set(lone.replace(" and ", "_and_").split(", ")) <= _truth(path).keys():
        assert_that(_figures(twice)).is_equal_to(_truth(path))
        return
    assert_that(twice.state).is_equal_to(sample.STATE.UNREADABLE)
    assert_that(twice.metrics).is_none()
    form = HELD[_kind(path)][0]
    assert_that(twice.reason).is_equal_to(
        f"2 files: 2 {form} files cannot be merged: they give {lone} only as "
        f"totals, and the totals of shards overlap. {WAY_OUT.get(form, OWN_DATA)}"
    )


def _shards(tool: str, name: str, *cases: str) -> Any:
    """Read the real files of several cases of a tool as the shards of one run."""
    paths = [RUNNERS / tool / case / name for case in cases]
    files = [(str(path.relative_to(RUNNERS)), path.read_bytes()) for path in paths]
    return sample.coverage_read.read(files, root="/work")


def test_two_packages_with_a_file_of_the_same_name_are_two_files() -> None:
    """coverage.py ran in each package: one util.py below each source folder."""
    together = _shards("coverage-py", "coverage.xml", "package-alpha", "package-beta")
    assert_that(together.reason).is_none()
    assert_that(_figures(together)).is_equal_to({"lines": [3, 4]})


def test_shards_that_istanbul_numbered_differently_are_refused() -> None:
    """Counter 0 is another method in each file; Istanbul's own merge says 1 of 3."""
    together = _shards(
        "istanbul-maps", "coverage-final.json", "first-left-out", "last-left-out"
    )
    assert_that(together.state).is_equal_to(sample.STATE.UNREADABLE)
    assert_that(together.metrics).is_none()
    assert_that(together.reason).is_equal_to(
        "2 files: 2 istanbul files cannot be merged: shape.js: the files number "
        "its statements, functions and branches differently, so their counts do "
        "not add up. Instrument every shard alike, or merge them with Istanbul's "
        "own tools and hand in one report."
    )


def test_shards_are_merged_statement_by_statement() -> None:
    """Each shard covers another part; together they cover what either did."""
    whole = (RUNNERS / "go/passed/cover.out").read_text("utf-8").splitlines()
    first = sample.lines(whole[0], whole[1], whole[3].replace(" 1 0", " 1 1"))
    second = sample.lines(whole[0], *whole[2:])
    assert_that(sample.figures(sample.shards(first, second))).is_equal_to(
        {"statements": (4, 5, None)}
    )
    assert_that(sample.figures(sample.read(first))).is_equal_to(
        {"statements": (2, 2, None)}
    )


def test_no_file_is_missing_and_a_bad_one_is_named() -> None:
    """Without a file the state is missing; a broken shard spoils the whole."""
    read, formats = sample.coverage_read.read, sample.coverage_read.Format
    missing = read([], formats.LCOV)
    assert_that(missing.state).is_equal_to(sample.STATE.MISSING)
    assert_that(missing.reason).is_equal_to("There is no lcov file")
    good = (RUNNERS / "go/passed/cover.out").read_bytes()
    bad = read([("good.out", good), ("dir/bad.out", b"\xff")])
    assert_that(bad.state).is_equal_to(sample.STATE.UNREADABLE)
    assert_that(bad.reason).starts_with("dir/bad.out: no coverage report")
    assert_that(bad.metrics).is_none()


@pytest.mark.parametrize("python", report_build.pythons())
def test_readers_run_isolated_on_every_supported_python(python: str) -> None:
    """``python3 -I`` finds every module, Python 3.10 included."""
    script = (
        "from pathlib import Path; from report.readers import coverage_read;"
        "files = [(name, Path(name).read_bytes()) for name in sys.argv[2:]];"
        "print([coverage_read.read([file]).state.value for file in files])"
    )
    one_of_each = {HELD[_kind(path)]: path for path in FILES}
    printed = report_build.isolated(python, script, *map(str, one_of_each.values()))
    assert_that(printed.strip()).is_equal_to(str(["measured"] * len(one_of_each)))
