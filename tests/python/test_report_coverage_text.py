# SPDX-License-Identifier: MIT
"""Rare and broken coverage files in text: LCOV and Go's cover profile (#2123).

The real files are in ``test_report_coverage_readers.py``. Here are the shapes
no sample run writes, made up and small: empty, cut off, foreign and
contradictory files, a total of 0, and how shards are merged by their paths.
"""

from __future__ import annotations

import re
from importlib import import_module

import pytest
import report_build
import report_coverage as sample
from assertpy import assert_that

lines, END = sample.lines, "end_of_record"
RUNNERS = report_build.ROOT / "tests" / "fixtures" / "runners"
#: One LCOV record: a function with a comma in its name and an end line.
RECORD = ("SF:a.c", "FN:1,3,f(int, int)", "FNDA:2,f(int, int)", "FN:5,g", "FNDA:0,g")
#: Two names that begin on line 1, of which one ran; one name on line 1.
TWINS = ("FN:1,f", "FN:1,g", "FNDA:1,f", "FNDA:0,g")
ONE, BOTH = ("FN:1,f", "FNDA:1,f"), ("FNF:2", "FNH:1")
#: Names as rustc writes them: they prove llvm-cov, which counts in its own way.
F, G, H = (f"_RNvCs1a2b3c_4calc1{name}" for name in "fgh")
RUSTC = (f"FN:1,{F}", f"FN:1,{G}", f"FNDA:1,{F}", f"FNDA:0,{G}")
#: A closure in f, as rustc names it: it begins on the line of its function.
CLOSURE = "_RNCNvCs1a2b3c_4calc1f0B3_"
INSIDE = (f"FN:1,{F}", f"FN:1,{CLOSURE}", f"FNDA:1,{F}", "FNF:2")
HUGE = "18446744073709551615"
SPLIT, THREE = ("DA:1,1", "DA:2,0", "DA:3,1"), ("LF:3", "LH:2")
TAKEN = ("BRF:2", "BRH:1", "LF:1", "LH:1")
LLVM_COV = RUNNERS / "llvm-cov" / "passed" / "lcov.info"
#: One function on line 1 that ran, two on line 2 that did not, two on line 3.
THREE_LINES = (
    *(f"FN:1,{F}", f"FN:2,{G}", f"FN:2,{G}2", f"FN:3,{H}", f"FN:3,{H}2"),
    *(f"FNDA:1,{F}", f"FNDA:0,{G}", f"FNDA:0,{G}2", f"FNDA:1,{H}", f"FNDA:1,{H}2"),
)
ANONYMOUS = ("FN:3,<anonymous>", "FN:7,<anonymous>", "FNDA:2,<anonymous>")
UNREADABLE = [
    ("", "the file is empty"),
    (" \n\t", "the file is empty"),
    ("3 passed in 0.1s", "no coverage report: the formats are LCOV"),
    ("[1, 2]", "no coverage report: the formats are LCOV"),
    (lines("SF:a.c", "DA:1,1"), "cut off: its last record has no end_of_record"),
    (lines("TN:"), "no record of a source file (SF:)"),
    (lines("SF:a.c", "SF:b.c"), "line 2: a record starts inside another one"),
    (lines("SF:a.c", "DA:1,many"), "line 2: DA is not a whole number"),
    (lines("SF:a.c", "DA:1"), "line 2: DA:1 has too few fields"),
    (
        lines("SF:a.c", "DA:1,1", "LF:2", "LH:1", END),
        "line 5: a.c: the record counts 1 of 2 lines and holds 1 of 1",
    ),
    (lines("SF:a.c", "LF:2", END), "line 3: a.c: half a count of lines"),
    # Without FNH only the number of the functions that are named is no half a count.
    (
        lines("SF:a.rs", *ONE, "FNF:2", "DA:1,1", END),
        "line 6: a.rs: half a count of functions",
    ),
    (lines("SF:a.c", "LF:2", "LH:1", "LH:2", END), "line 4: LH is there twice"),
    (lines("SF:a.c", "LF:1", "LH:2", END), "line 4: a.c: 2 hit of 1 lines"),
    # A wrong count hides behind no other record, and none is dropped.
    (lines("SF:a.c", "LF:5", "LH:10", END, "SF:b.c", "DA:1,0", END), "10 hit of 5"),
    (lines("SF:a.c", "FNF:0", "FNH:1", END), "a.c: 1 hit of 0 functions"),
    # Counts cannot be merged, so a source file that is only counted counts once.
    (
        lines("SF:a.c", "LF:2", "LH:1", END, "SF:a.c", "LF:2", "LH:1", END),
        "two records",
    ),
    (lines("SF:a.c", "DA:1,1", END, "SF:a.c", "LF:2", "LH:1", END), "two records"),
    # A line of a record that lost its record would be lost with its numbers.
    (lines("TN:", "DA:1,1", END, "SF:b.c", "DA:1,0", END), "DA stands outside every"),
    (lines("SF:a.c", "DA:1,1", END, END), "end_of_record stands outside every"),
    # Two names on one line are one function or two, never three.
    (
        lines("SF:a.c", *TWINS, "FNF:3", "FNH:1", END),
        "a.c: the record counts 1 of 3 functions and holds 1 of 2",
    ),
    (lines("SF:a.c", "FNA:0,1", END), "line 2: FNA:0,1 has too few fields"),
    (lines("SF:a.c", "FNL:0", END), "line 2: FNL:0 has too few fields"),
    # A line counts once more for a function it lies in, and not more than hit.
    (
        lines("SF:a.c", *TWINS, "DA:1,1", "DA:2,0", "LF:2", "LH:2", END),
        "a.c: the record counts 2 of 2 lines and holds 1 of 2",
    ),
    (
        lines("SF:a.c", *TWINS, "DA:1,1", "LF:3", "LH:1", END),
        "a.c: the record counts 1 of 3 lines and holds 1 of 1",
    ),
    (
        lines("SF:a.c", *ONE, "FNF:1", "FNH:1", END, "SF:a.c", *TWINS, *BOTH, END),
        "a.c: its functions are named by line here and by name there",
    ),
    # bun writes the order of llvm-cov and a TN, also with a strange line below it.
    (
        lines("TN:", "Bail out!", "SF:a.js", *BOTH, "DA:1,1", "LF:2", "LH:1", END),
        "a.js: the record counts 1 of 2 lines and holds 1 of 1",
    ),
    # Only names of rustc prove llvm-cov: with other names nothing is let through.
    (
        lines("SF:a.js", *TWINS, "FN:1,h", "FNDA:1,h", "FNF:2", "FNH:2", END),
        "a.js: the record counts 2 of 2 functions and holds 2 of 3",
    ),
    (
        lines("SF:a.js", *TWINS, "DA:1,2", "DA:2,0", "LF:3", "LH:2", END),
        "a.js: the record counts 2 of 3 lines and holds 1 of 2",
    ),
    # llvm-cov counts a line that ran once more, never one that did not run.
    (
        lines("SF:a.rs", *RUSTC, *BOTH, "DA:1,0", "DA:2,0", "LF:2", "LH:1", END),
        "a.rs: the record counts 1 of 2 lines and holds 0 of 2",
    ),
    # One function begins above line 1, so line 1 counts once.
    (
        lines("SF:a.rs", *RUSTC, "FNF:1", "FNH:1", "DA:1,1", "LF:2", "LH:1", END),
        "a.rs: the record counts 1 of 2 lines and holds 1 of 1",
    ),
    # Two functions have four lines at most, and the one that ran has two.
    (
        lines("SF:a.rs", *RUSTC, *BOTH, "DA:1,2", "DA:2,0", "LF:5", "LH:2", END),
        "a.rs: the record counts 2 of 5 lines and holds 1 of 2",
    ),
    (
        lines("SF:a.rs", *RUSTC, *BOTH, "DA:1,2", "DA:2,0", "LF:4", "LH:3", END),
        "a.rs: the record counts 3 of 4 lines and holds 1 of 2",
    ),
    # Every function has a line, and one that ran has a line that ran.
    (
        lines("SF:a.rs", *RUSTC, *BOTH, "DA:1,2", "DA:2,0", "LF:1", "LH:1", END),
        "a.rs: the record counts 1 of 1 lines and holds 1 of 2",
    ),
    (
        lines("SF:a.rs", *RUSTC, *BOTH, "DA:1,2", "DA:2,0", "LF:2", "LH:0", END),
        "a.rs: the record counts 0 of 2 lines and holds 1 of 2",
    ),
    # One function has no more lines than there are.
    (
        lines("SF:a.c", *ONE, "FNF:1", "FNH:1", *SPLIT, "LF:4", "LH:2", END),
        "a.c: the record counts 2 of 4 lines and holds 2 of 3",
    ),
    # No branch ran in the list, so none did.
    (
        lines("SF:a.c", *ONE, "FNF:1", "FNH:1", "DA:1,1", "BRDA:1,0,0,-", *TAKEN, END),
        "a.c: the record counts 1 of 2 branches and holds 0 of 1",
    ),
    # Only the order of the lines proves llvm-cov: here a title, there another order.
    (
        lines("TN:", "SF:a.rs", *RUSTC, *BOTH, "DA:1,2", "DA:2,0", *THREE, END),
        "a.rs: the record counts 2 of 3 lines and holds 1 of 2",
    ),
    (
        lines("SF:a.rs", *RUSTC, "DA:1,2", "DA:2,0", *BOTH, *THREE, END),
        "a.rs: the record counts 2 of 3 lines and holds 1 of 2",
    ),
    # A closure that did not run counts no line as run.
    (
        lines("SF:a.rs", *INSIDE, "FNH:1", "DA:1,2", "LF:2", "LH:2", END),
        "a.rs: the record counts 2 of 2 lines and holds 1 of 1",
    ),
    # A closure shares its first and its last line, and no third one.
    (
        lines(
            *("SF:a.rs", *INSIDE, f"FNDA:1,{CLOSURE}", "FNH:2"),
            *("DA:1,1", "DA:2,1", "DA:3,1", "LF:6", "LH:6", END),
        ),
        "a.rs: the record counts 6 of 6 lines and holds 3 of 3",
    ),
    # One function ran, so no line ran in two of them.
    (
        lines(
            *("SF:a.rs", *INSIDE, f"FNDA:1,{CLOSURE}", f"FN:1,{CLOSURE}2"),
            *("FNH:1", "DA:1,1", "LF:2", "LH:2", END),
        ),
        "a.rs: the record counts 2 of 2 lines and holds 1 of 1",
    ),
    # Only one function has begun on line 1, whatever begins below.
    (
        lines(
            *("SF:a.rs", f"FN:1,{F}", f"FN:10,{G}", f"FN:10,{CLOSURE}"),
            *(f"FNDA:1,{F}", "FNF:3", "FNH:1", "DA:1,1", "LF:2", "LH:2", END),
        ),
        "a.rs: the record counts 2 of 2 lines and holds 1 of 1",
    ),
    # No name on line 2 ran, so at least one function did not run.
    (
        lines("SF:a.rs", *THREE_LINES, "FNF:3", "FNH:3", END),
        "a.rs: the record counts 3 of 3 functions and holds 3 of 5",
    ),
    (
        lines("SF:a.js", *ANONYMOUS, "FNDA:0,<anonymous>", "FNDA:1,<anonymous>", END),
        "<anonymous> begins 2 times and has more hit counts than that",
    ),
    (lines("SF:a.c", "DA:1," + "9" * 21, END), "DA is not a whole number of at most"),
    (lines("mode: set", "a.go:1.1,2.2 1"), "line 2 is no block of a cover profile"),
    (
        lines("mode: set", "a.go:1.1,2.2 1 1", "a.go:1.1,2.2 2 1"),
        "line 3: statements: a block is given two sizes",
    ),
    (lines("mode: maybe"), "a cover profile starts with mode: set, count or atomic"),
]
NOTHING = [
    (lines("SF:a.c", END), "lcov"),
    (lines("SF:a.c", "LF:0", "LH:0", END), "lcov"),
    (lines("mode: atomic"), "go-cover"),
]
COUNTED: list[tuple[str, sample.Figures]] = [
    # The function g never ran; f's name holds a comma.
    (lines(*RECORD, END), {"functions": (1, 2, None)}),
    # A branch that never ran is "-"; a line named twice is one line.
    (
        lines(*RECORD, "DA:2,3", "DA:2,0", "BRDA:2,0,a,b,-", "BRDA:2,0,1,4", END),
        {"lines": (1, 1, None), "branches": (1, 2, None), "functions": (1, 2, None)},
    ),
    # The same source file in two records is one file.
    (
        lines("SF:a.c", "DA:1,0", END, "SF:a.c", "DA:1,2", "DA:2,0", END),
        {"lines": (1, 2, None)},
    ),
    # A record that only counts is kept beside one that names its lines.
    (
        lines("SF:a.c", "LF:4", "LH:1", END, "SF:b.c", "DA:1,1", END),
        {"lines": (2, 5, None)},
    ),
    # llvm-cov and lcov 2: the names on one line are one function.
    (lines("SF:a.rs", *TWINS, "FNF:1", "FNH:1", END), {"functions": (1, 1, None)}),
    # tarpaulin: how many functions it names, and never how many ran.
    (
        lines("TN:", "SF:a.rs", *TWINS, "FNF:2", "DA:1,1", "LF:1", "LH:1", END),
        {"lines": (1, 1, None), "functions": (1, 2, None)},
    ),
    (
        lines("TN:", "SF:a.rs", "FNF:0", "DA:1,1", "LF:1", "LH:1", END),
        {"lines": (1, 1, None)},
    ),
    # Istanbul: two functions that begin on one line are two.
    (lines("SF:a.js", *TWINS, *BOTH, END), {"functions": (1, 2, None)}),
    # Both in one record of rustc: no count of names fits, so the count stands.
    (
        lines("SF:a.rs", *RUSTC, f"FN:1,{H}", f"FNDA:1,{H}", "FNF:2", "FNH:2", END),
        {"functions": (2, 2, None)},
    ),
    (
        lines("SF:a.rs", *THREE_LINES, "FNF:4", "FNH:3", END),
        {"functions": (3, 4, None)},
    ),
    # One name that begins on two lines is two functions, in the order of the file.
    (
        lines("SF:a.js", *ANONYMOUS, "FNDA:0,<anonymous>", "FNF:2", "FNH:1", END),
        {"functions": (1, 2, None)},
    ),
    # A hot loop: how often a line ran may be more than there may be lines.
    (
        lines("SF:a.c", "DA:1,18446744073709551615", "BRDA:1,0,0,9999999999", END),
        {"lines": (1, 1, None), "branches": (1, 1, None)},
    ),
    # lcov 2 names a function by FNL and FNA; a second FNA is another name of it.
    (
        lines(
            *("SF:a.c", "FNL:0,3,5", "FNA:0,1,f", "FNA:0,0,alias"),
            *("FNL:1,7", "FNA:1,0,g", "FNF:2", "FNH:1", END),
        ),
        {"functions": (1, 2, None)},
    ),
    # llvm-cov counts line 1 for f and for g: its own count is the figure.
    (
        lines(
            *("SF:a.rs", *INSIDE[:-1], f"FNDA:1,{CLOSURE}", "FNF:2", "FNH:2"),
            *("DA:1,2", "DA:2,0", "LF:3", "LH:2", END),
        ),
        {"lines": (2, 3, None), "functions": (2, 2, None)},
    ),
    # What ran very often: a function by FNDA, one by FNA, a block of Go.
    (lines("SF:a.c", "FN:1,f", f"FNDA:{HUGE},f", END), {"functions": (1, 1, None)}),
    (
        lines("SF:a.c", "FNL:0,1", f"FNA:0,{HUGE},f", END),
        {"functions": (1, 1, None)},
    ),
    (
        lines("mode: count", f"a.go:1.1,2.2 1 {HUGE}"),
        {"statements": (1, 1, None)},
    ),
    # A block named twice is the same statements; a second profile may follow.
    (
        lines(
            *("mode: count", "a.go:1.1,2.2 3 0", "a.go:1.1,2.2 3 7"),
            *("mode: count", "b.go:1.1,2.2 1 0"),
        ),
        {"statements": (3, 4, None)},
    ),
]


@pytest.mark.parametrize(("text", "reason"), UNREADABLE)
def test_a_text_file_that_cannot_be_trusted_gives_a_reason_and_no_number(
    text: str, reason: str
) -> None:
    """Empty, cut off, foreign and contradictory files are unreadable, and say why."""
    sample.refused(text, reason)


@pytest.mark.parametrize(("text", "form"), NOTHING)
def test_a_text_file_of_no_code_is_nothing_to_measure(text: str, form: str) -> None:
    """A report without a line or a statement says so, and gives no percentage."""
    sample.nothing(text, form)


@pytest.mark.parametrize(("text", "expected"), COUNTED)
def test_lcov_and_go_are_counted_as_they_define_themselves(
    text: str, expected: sample.Figures
) -> None:
    """Every figure is read or counted from what the file says, and nothing else."""
    sample.counted(text, expected)


def _record(source: str, *hits: int) -> str:
    """Return an LCOV file of one source file with these hits on its lines."""
    data = [f"DA:{line},{count}" for line, count in enumerate(hits, start=1)]
    text: str = lines(f"SF:{source}", *data, END)
    return text


@pytest.mark.parametrize(
    ("first", "second", "root", "merged"),
    [
        # Relative paths need no root: the same name is the same file.
        ("src/a.c", "src/a.c", None, (2, 2)),
        ("src/a.c", "./src//a.c", None, (2, 2)),
        ("src/a.c", "src/b.c", None, (2, 4)),
        # Below the root, two shards name a file alike wherever each of them ran.
        ("/w/src/a.c", "/w/src/a.c", "/w", (2, 2)),
        ("/w/src/a.c", "/w/src/b.c", "/w/", (2, 4)),
        ("/w/src/a.c", "src/a.c", "/w", (2, 2)),
        ("C:\\w\\src\\a.c", "C:\\w\\src\\a.c", "C:\\w", (2, 2)),
        # The same absolute path in every shard is the same file.
        ("/w/src/a.c", "/w/src/a.c", None, (2, 2)),
        ("/opt/lib/a.c", "/opt/lib/a.c", "/w", (2, 2)),
    ],
)
def test_shards_are_merged_by_the_path_of_each_source_file(
    first: str, second: str, root: str | None, merged: tuple[int, int]
) -> None:
    """One shard covers line 1 and the other line 2; a file is never counted twice."""
    coverage = sample.shards(_record(first, 1, 0), _record(second, 0, 1), root=root)
    assert_that(coverage.reason).is_none()
    assert_that(sample.figures(coverage)).is_equal_to({"lines": (*merged, None)})


@pytest.mark.parametrize(
    ("first", "second", "root", "odd"),
    [
        # Two machines, two names for one file: adding them would count it twice.
        ("/r1/src/a.c", "/r2/src/a.c", None, "2 source files"),
        ("/r1/src/a.c", "/r2/src/a.c", "/r1", "1 source file"),
        # Without the root nobody can tell two files from one file named twice.
        ("/w/src/a.c", "/w/src/b.c", None, "2 source files"),
        ("C:\\w\\a.c", "D:\\w\\a.c", None, "2 source files"),
        (r"\\one\w\a.c", r"\\two\w\a.c", "/w", "2 source files"),
    ],
)
def test_shards_that_name_absolute_paths_differently_are_refused(
    first: str, second: str, root: str | None, odd: str
) -> None:
    """A file outside that is not in every shard gives a reason without its path."""
    coverage = sample.shards(_record(first, 1, 0), _record(second, 0, 1), root=root)
    assert_that(coverage.state).is_equal_to(sample.STATE.UNREADABLE)
    assert_that(coverage.metrics).is_none()
    assert_that(coverage.reason).is_equal_to(
        f"2 files: 2 lcov files cannot be merged: {odd} outside the workspace, "
        "not named by every file, could count twice. Measure only files of the "
        "workspace, or merge the tool's own data and hand in one report."
    )


def test_shards_never_join_functions_however_each_names_them() -> None:
    """One line or one name in two files does not say that a function is the same."""
    first = lines("SF:a.rs", "FN:4,one", "FNDA:0,one", "FNF:1", "FNH:0", END)
    second = lines("SF:a.rs", "FN:4,two", "FNDA:3,two", "FNF:1", "FNH:1", END)
    by_name = lines("SF:a.rs", *RUSTC, *BOTH, END)
    for pair in ((first, second), (first, first), (by_name, by_name)):
        only = sample.shards(*pair)
        assert_that(only.metrics).is_none()
        assert_that(only.reason).is_equal_to(sample.nothing_joins("functions", "lcov"))
    with_lines = [
        text.replace("end_of_record", "DA:4,1\nend_of_record")
        for text in (first, second)
    ]
    kept = sample.shards(*with_lines)
    assert_that(sample.figures(kept)).is_equal_to({"lines": (1, 1, None)})
    assert_that(kept.reason).is_equal_to(sample.left_out("Functions", "lcov"))


@pytest.mark.parametrize(
    ("counts", "expected"),
    [
        # The file as cargo-llvm-cov wrote it: 3 more lines than it names.
        (("LF:32", "LH:27"), (27, 32)),
        (("LF:29", "LH:24"), (24, 29)),
        # Nine functions of which eight ran: each has a line, and none has more than
        # there are from its beginning to the end of the file.
        (("LF:9", "LH:8"), (8, 9)),
        (("LF:8", "LH:8"), None),
        (("LF:9", "LH:7"), None),
        (("LF:212", "LH:166"), (166, 212)),
        (("LF:213", "LH:166"), None),
        (("LF:212", "LH:167"), None),
    ],
)
def test_llvm_cov_counts_no_more_lines_than_its_functions_allow(
    counts: tuple[str, str], expected: tuple[int, int] | None
) -> None:
    """The real file of cargo-llvm-cov, with the counts it could and could not give."""
    real = LLVM_COV.read_text("utf-8")
    changed = real.replace("LF:32", counts[0]).replace("LH:27", counts[1])
    coverage = sample.read(changed)
    figure = sample.figures(coverage).get("lines") if coverage.metrics else None
    assert_that(figure and figure[:2]).is_equal_to(expected)


def test_lines_cut_from_the_real_file_of_llvm_cov_are_missed_beyond_its_room() -> None:
    """The totals can be larger than the list, so with one line gone they stand.

    The lines that are left must have room for them.
    """
    real = LLVM_COV.read_text("utf-8")
    one = sample.read(real.replace("DA:11,0\n", ""))
    assert_that(sample.figures(one)["lines"][:2]).is_equal_to((27, 32))
    left = re.sub(r"^DA:(?!4,).*\n", "", real, flags=re.MULTILINE)
    sample.refused(left, "the record counts 27 of 32 lines and holds 1 of 1")


def test_a_file_over_a_limit_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """The size limit of the test readers holds, and so does one for the units."""
    monkeypatch.setattr(sample.coverage_read, "MAX_JSON_BYTES", 8)
    sample.refused("mode: set\n", "larger than 8 bytes")
    monkeypatch.undo()
    units = import_module("report.readers.coverage_units")
    monkeypatch.setattr(units, "MAX_UNITS", 1)
    two = lines("mode: set", "a.go:1.1,2.2 2 1", "a.go:3.1,4.2 2 1")
    sample.refused(two, "line 3: more than 1 lines, branches and functions")


def test_large_blocks_of_go_take_no_room_and_are_bounded() -> None:
    """A block weighs its statements: 300 lines stay 300 units, and a sum is checked."""
    blocks = [f"a.go:{line}.1,{line}.9 99999 {line % 2}" for line in range(300)]
    sample.counted(
        lines("mode: set", *blocks), {"statements": (150 * 99999, 300 * 99999, None)}
    )
    huge = [f"a.go:{line}.1,{line}.9 999999999 1" for line in range(2)]
    sample.refused(lines("mode: set", *huge), "more than 999999999 statements")
