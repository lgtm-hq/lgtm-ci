# SPDX-License-Identifier: MIT
"""Every file that llvm-cov can write is read, with its own totals (#2216).

The small real records are from public projects in Rust and C++, and from made-up C
and Swift; ``summary.json`` has what llvm-cov's own summary says about the same files.
The simulator makes records as LLVM's source does: the list joins all copies of all
functions, the totals take the best of the copies of each function.
"""

from __future__ import annotations

import json
import random
from collections import defaultdict
from dataclasses import dataclass, field

import pytest
import report_coverage as sample
from assertpy import assert_that
from publisher_run import PROJECT_ROOT

REAL = PROJECT_ROOT / "tests/fixtures/llvm-cov"
RECORDS = {
    text.partition("\n")[0].removeprefix("SF:"): f"{text}end_of_record\n"
    for text in (REAL / "lcov.info").read_text("utf-8").split("end_of_record\n")[:-1]
}
TRUTH = json.loads((REAL / "summary.json").read_text("utf-8"))
RUNS = 1500


def test_the_samples_have_a_truth_each() -> None:
    """No record is left out of the comparison below."""
    assert_that(set(RECORDS)).is_equal_to(set(TRUTH))


@pytest.mark.parametrize("source", RECORDS)
def test_the_totals_of_llvm_cov_are_the_figure(source: str) -> None:
    """Whether they are larger or smaller than what the record lists."""
    figures = sample.figures(sample.read(RECORDS[source]))
    said = {name: tuple(pair) for name, pair in TRUTH[source].items() if pair[1]}
    assert_that({name: found[:2] for name, found in figures.items()}).is_equal_to(said)


def test_a_whole_file_is_the_sum_of_its_records() -> None:
    """As the last line of llvm-cov's own report."""
    figures = sample.figures(sample.read("".join(RECORDS.values())))
    for name, found in figures.items():
        pairs = [pair[name] for pair in TRUTH.values()]
        whole = tuple(sum(numbers) for numbers in zip(*pairs, strict=True))
        assert_that(found[:2]).described_as(name).is_equal_to(whole)


@pytest.mark.parametrize("functions", ["", "FNF:1\nFNH:1\n"], ids=["dart", "bun"])
def test_a_record_of_another_tool_in_the_file_changes_nothing(functions: str) -> None:
    """A project may put the reports of two languages into one file."""
    other = f"TN:\nSF:a.js\n{functions}DA:1,1\nLF:1\nLH:1\nend_of_record\n"
    source = "/work/itertools/src/diff.rs"
    for text in (other + RECORDS[source], RECORDS[source] + other):
        figures = sample.figures(sample.read(text))
        assert_that(figures["lines"][:2]).is_equal_to((19, 38))


GENINFO = """TN:
SF:a.c
FN:1,a
FNDA:1,a
FNF:1
FNH:1
{branches}DA:1,1
LF:1
LH:1
end_of_record
SF:b.h
FN:1,b
FNDA:1,b
FNF:1
FNH:1
DA:1,1
DA:2,0
LF:2
LH:{hit}
end_of_record
"""


@pytest.mark.parametrize("branches", ["", "BRDA:1,0,0,1\nBRDA:1,0,1,0\nBRF:2\nBRH:1\n"])
@pytest.mark.parametrize("hit", [1, 2])
def test_geninfo_is_not_taken_for_llvm_cov(hit: int, branches: str) -> None:
    """Its order can be the same, and only the first record has a ``TN``."""
    coverage = sample.read(GENINFO.format(hit=hit, branches=branches))
    assert_that(str(coverage.state)).is_equal_to(
        "measured" if hit == 1 else "unreadable"
    )


@pytest.mark.parametrize(
    "gone", ["BRDA:2,0,0,0\n", "BRDA:2,0,1,1\n", "BRDA:383,0,1,-\n"]
)
def test_half_a_condition_is_a_damaged_file(gone: str) -> None:
    """llvm-cov writes both ways of every condition."""
    (text,) = [text for text in RECORDS.values() if gone in text]
    coverage = sample.read(text.replace(gone, "", 1))
    assert_that(str(coverage.state)).is_equal_to("unreadable")


@dataclass
class _File:
    """A source file as llvm-cov sees it."""

    names: list[tuple[int, int]] = field(default_factory=list)
    #: For each line in the list, what the copies that have it say.
    lines: dict[int, list[bool]] = field(default_factory=lambda: defaultdict(list))
    found: int = 0
    hit: int = 0
    functions: int = 0
    ran: int = 0

    def add(self, dice: random.Random, first: int, last: int, copies: int) -> None:
        """Add a function, whose copies have different lines and ran different ones."""
        most = most_hit = 0
        ran = False
        for _ in range(copies):
            inside = range(first + 1, last)
            own = {first, last, *(n for n in inside if dice.random() < 0.8)}
            runs = dice.random() < 0.6
            hits = {n for n in own if runs and (n == first or dice.random() < 0.7)}
            for line in own:
                self.lines[line].append(line in hits)
            self.names.append((first, int(runs)))
            most, most_hit = max(most, len(own)), max(most_hit, len(hits))
            ran = ran or runs
        self.found, self.hit = self.found + most, self.hit + most_hit
        self.functions, self.ran = self.functions + 1, self.ran + ran

    def record(self, dice: random.Random) -> str:
        """Return the record. A copy that did not run can hide that another one did."""
        starts = {line for line, ran in self.names if ran}
        rows = ["SF:a.cc"]
        rows += [f"FN:{line},f{n}" for n, (line, _) in enumerate(self.names)]
        rows += [f"FNDA:{ran},f{n}" for n, (_, ran) in enumerate(self.names)]
        rows += [f"FNF:{self.functions}", f"FNH:{self.ran}"]
        for line, said in sorted(self.lines.items()):
            hidden = not all(said) and line not in starts and dice.random() < 0.3
            rows.append(f"DA:{line},{int(any(said) and not hidden)}")
        rows += ["BRF:0", "BRH:0", f"LF:{self.found}", f"LH:{self.hit}"]
        return "\n".join([*rows, "end_of_record", ""])


def _simulated(dice: random.Random) -> _File:
    """Return a file with functions beside, inside and behind one another."""
    file, line = _File(), dice.randrange(1, 9)
    for _ in range(dice.randrange(1, 7)):
        last = line + dice.randrange(0, 12)
        file.add(dice, line, last, dice.choice((1, 1, 2, 5)))
        for _ in range(dice.randrange(0, 3)):  # closures, some of them on one line
            begin = dice.randrange(line, last + 1)
            end = dice.randrange(begin, last + 1)
            file.add(dice, begin, end, dice.choice((1, 2)))
        line = last + dice.randrange(0, 3)
    for _ in range(dice.randrange(0, 3)):  # a macro of a header is in no function
        file.lines[dice.randrange(1, line + 9)].append(dice.random() < 0.5)
    return file


def test_every_record_that_llvm_cov_can_make_is_read() -> None:
    """No simulated file is refused, and the figure is the one of its totals."""
    larger = smaller = 0
    for seed in range(RUNS):
        dice = random.Random(seed)
        file = _simulated(dice)
        text = file.record(dice)
        coverage = sample.read(text)
        assert_that(coverage.reason).described_as(f"seed {seed}\n{text}").is_none()
        figure = sample.figures(coverage)["lines"][:2]
        assert_that(figure).described_as(text).is_equal_to((file.hit, file.found))
        listed = sum(not row.endswith(",0") for row in text.split() if row[:3] == "DA:")
        larger, smaller = larger + (file.hit > listed), smaller + (file.hit < listed)
    # The simulator is of no use when its totals agree with its list.
    assert_that(min(larger, smaller)).is_greater_than(RUNS // 20)
