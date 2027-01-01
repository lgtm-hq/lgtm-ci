# SPDX-License-Identifier: MIT
"""No coverage file gets a number that it does not say itself (#2123).

The generator in ``report_coverage_damage.py`` changes every real coverage file
in many ways and counts each result with a counter of its own. The cases below
it are the ones a review found first, each in the smallest form.
"""

from __future__ import annotations

from importlib import import_module
from pathlib import Path

import pytest
import report_coverage as sample
import report_coverage_damage as damage
import report_coverage_scan as counter
from assertpy import assert_that

CHANGES = 300  # for each file; many more by hand, see report_coverage_damage.py
FILES = damage.real_files()
IDS = [str(path.relative_to(damage.RUNNERS.parent)) for _, path in FILES]
MISSED = '<class filename="a"><lines><line number="1" hits="0"/></lines></class>'
ONE_MISSED = f"<packages><package><classes>{MISSED}</classes></package></packages>"
ALL_OF_100 = 'line-rate="1" lines-valid="100" lines-covered="100"'
RECORD = "SF:a.c\nLF:2\nLH:1\nend_of_record\n"
TWINS = "FN:1,f\nFN:1,g\n"
NESTED = ONE_MISSED.replace("<lines>", '<class filename="b"/><lines>')
RUSTC = "FN:1,_RNvCs1a2b3c_4calc1f\nFN:1,_RNvCs1a2b3c_4calc1g\n"
BELOW = (
    "FN:1,_RNvCs1a2b3c_4calc1f\nFN:10,_RNvCs1a2b3c_4calc1g\n"
    "FN:10,_RNvCs1a2b3c_4calc1h\nFNDA:1,_RNvCs1a2b3c_4calc1f\n"
)
#: One function on line 1 and two on line 3 ran, the two on line 2 did not.
UNHIT = "".join(
    f"FN:{line},_RNvCs1a2b3c_4calc1{name}\nFNDA:{line % 2},_RNvCs1a2b3c_4calc1{name}\n"
    for line, name in ((1, "f"), (2, "g"), (2, "h"), (3, "i"), (3, "j"))
)
TEN_OF_11 = 'line-rate="0.9000000000000001" lines-valid="11" lines-covered="10"'
TEN_LINES = ONE_MISSED.replace(
    "<lines>",
    "<lines>" + "".join(f'<line number="{n}" hits="1"/>' for n in range(2, 12)),
)
CONDITIONS = ONE_MISSED.replace('hits="0"', 'hits="0" condition-coverage="100% (5/2)"')
BOTH_LISTS = (
    '{"meta": {"version": "7.18.1"}, "files": {"a.py": {"executed_lines": [1], '
    '"missing_lines": [1]}}, "totals": {"covered_lines": 1, "num_statements": 1}}'
)
SUMMARY = '{"total": {"lines": %s}, "a.js": {"lines": {"total": 3, "covered": 1}}}'
REPORT = '<report name="r"><counter type="%s" missed="0" covered="3"/></report>'
TOTALS = (
    '{"meta": {}, "totals": {"covered_lines": %d, "num_statements": 8}, "files": {}}'
)
#: What the review found: each file gave a number that it contradicts itself.
CONTRADICTIONS = [
    ("cobertura", f"<coverage {ALL_OF_100}>{ONE_MISSED}</coverage>"),
    ("jacoco", REPORT % "LINE"),
    ("jacoco", REPORT % "INSTRUCTION"),
    ("coverage.py", TOTALS % 5),
    ("coverage.py", TOTALS % -1),
    ("lcov", "SF:a.c\nLF:5\nLH:10\nend_of_record\nSF:b.c\nDA:1,0\nend_of_record\n"),
    ("lcov", "SF:a.c\nFNF:0\nFNH:1\nend_of_record\n"),
    ("lcov", RECORD + RECORD),
    ("lcov", "DA:1,1\nend_of_record\nSF:b.c\nDA:1,0\nend_of_record\n"),
    # Round 4: two names on one line are one function or two, never three; and
    # a line counts once more for a function it lies in, not twice more.
    ("lcov", f"SF:a.c\n{TWINS}FNDA:1,f\nFNF:3\nFNH:1\nend_of_record\n"),
    ("lcov", f"SF:a.c\n{TWINS}DA:1,1\nLF:3\nLH:1\nend_of_record\n"),
    ("cobertura", f"<coverage {ALL_OF_100}>{NESTED}</coverage>"),
    # Round 6, what a review found inside an allowance: lines cut from a file
    # that is not llvm-cov's, a hit line nobody names, an unhit function, a rate
    # beside its counts, more conditions covered than there are, a pct in words.
    ("lcov", f"SF:a.js\n{TWINS}FNF:2\nFNH:0\nDA:1,1\nLF:3\nLH:2\nend_of_record\n"),
    ("lcov", f"SF:a.rs\n{RUSTC}FNF:2\nFNH:0\nDA:1,0\nLF:2\nLH:1\nend_of_record\n"),
    ("lcov", f"SF:a.rs\n{UNHIT}FNF:3\nFNH:3\nend_of_record\n"),
    # Round 7: one function has begun on line 1; and no function ran.
    ("lcov", f"SF:a.rs\n{BELOW}FNF:3\nFNH:1\nDA:1,1\nLF:2\nLH:2\nend_of_record\n"),
    ("lcov", f"SF:a.rs\n{RUSTC}FNF:2\nFNH:0\nDA:1,1\nLF:2\nLH:2\nend_of_record\n"),
    ("cobertura", f"<coverage {TEN_OF_11}>{TEN_LINES}</coverage>"),
    ("cobertura", f"<coverage {ALL_OF_100}>{CONDITIONS}</coverage>"),
    ("istanbul", SUMMARY % '{"total": 3, "covered": 1, "pct": "Unknown"}'),
    ("coverage.py", BOTH_LISTS),
    ("istanbul", SUMMARY % '{"total": 4, "covered": 1}'),
    ("istanbul", '{"total": {"lines": {"total": 1000000000000000, "covered": 1}}}'),
    ("go-cover", "mode: set\na.go:1.1,2.2 1 1\na.go:1.1,2.2 2 1\n"),
]
#: What is no report of its format at all, and so no report of nothing either.
FOREIGN = [
    ("cobertura", "<coverage><project/></coverage>"),
    ("jacoco", "<report><table/></report>"),
    ("istanbul", '{"a.js": {"s": {}}}'),
    ("coverage.py", '{"totals": {"covered_lines": 1, "num_statements": 1}}'),
    ("go-cover", "mode: maybe\n"),
]


@pytest.mark.parametrize(("form", "path"), FILES, ids=IDS)
def test_no_change_to_a_real_file_gives_a_number_it_does_not_say(
    form: str, path: Path
) -> None:
    """The law holds for the file as it is and for each damaged one."""
    broken, read = damage.violations(form, path, CHANGES)
    assert_that(broken[:5]).described_as(f"{len(broken)} in all").is_empty()
    # Many changes are harmless, so the law is tried on numbers, not on refusals.
    assert_that(read).is_greater_than(CHANGES // 20)


@pytest.mark.parametrize(("form", "raw"), CONTRADICTIONS)
def test_a_file_that_contradicts_itself_gives_a_reason(form: str, raw: str) -> None:
    """The counter sees the contradiction, and the reader gives no number."""
    with pytest.raises(counter.Wrong):
        counter.scan(form, raw.encode())
    coverage = sample.read(raw)
    assert_that(coverage.state).is_equal_to(sample.STATE.UNREADABLE)
    assert_that(coverage.reason).is_not_empty()
    assert_that(damage.broken_law(form, raw.encode())).is_empty()


@pytest.mark.parametrize(("form", "raw"), FOREIGN)
def test_a_file_of_no_format_is_no_report_of_nothing(form: str, raw: str) -> None:
    """What only looks like a format is unreadable, never "nothing to measure"."""
    assert_that(counter.scan(form, raw.encode())).is_none()
    assert_that(sample.read(raw).state).is_equal_to(sample.STATE.UNREADABLE)


def test_the_counter_gives_the_figures_of_a_real_file() -> None:
    """A blind counter would find every reader without a fault."""
    forms = {form: path for form, path in FILES if "passed" in path.parts}
    assert_that(set(forms)).is_equal_to(set(damage.FORMS.values()))
    for form, path in forms.items():
        said = counter.scan(form, path.read_bytes()) or counter.Said()
        read = sample.figures(sample.read(path.read_text("utf-8")))
        counted = {name: found for name, found in said.figures.items() if found[1]}
        assert_that(counted).is_equal_to(
            {name: found[:2] for name, found in read.items()}
        )


def test_a_reader_that_compares_nothing_is_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without the comparison of totals and lines the generator finds numbers."""
    units = import_module("report.readers.coverage_units")
    monkeypatch.setattr(units.Held, "settle", lambda self: self)
    found = [
        damage.violations(form, path, 500)[0]
        for form, path in FILES
        if path.name == "coverage.json"
    ]
    assert_that(sum(map(len, found))).is_greater_than(3)
