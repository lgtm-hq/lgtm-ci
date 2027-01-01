# SPDX-License-Identifier: MIT
"""Rare and broken coverage files in XML: Cobertura and JaCoCo (#2123).

Made up and small, beside the real files of ``test_report_coverage_readers.py``:
declarations that must never be followed, figures that contradict themselves, a
total of 0, and a rate that is the only figure of a report.
"""

from __future__ import annotations

import pytest
import report_coverage as sample
from assertpy import assert_that

ENTITY = '<!DOCTYPE coverage [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
FOREIGN = '<!DOCTYPE coverage SYSTEM "http://example.test/x.dtd"><coverage/>'
ALL = 'line-rate="1" lines-valid="{0}" lines-covered="{0}" '
NO_BRANCHES = 'branches-valid="0" branches-covered="0" branch-rate="1.0"'
HALF = 'branches-valid="2" branches-covered="1" branch-rate="0.5"'
GCOVR = (
    "<!DOCTYPE coverage SYSTEM 'https://github.com/cobertura/cobertura/blob/"
    "e5eea8679ebce047ec6ccdfdbf6cf2c14b376875/cobertura/src/site/htdocs/xml/"
    "coverage-04.dtd'>"
)
HIT, MISSED = '<line number="{}" hits="1"/>', '<line number="{}" hits="0"/>'
#: 7 of 12 lines with the rate as coverlet writes it.
SEVEN = 'lines-valid="12" lines-covered="7" line-rate="0.5832999999999999"'
#: Istanbul's root: five of seven branches, of which its lines name two.
ISTANBUL = (
    'version="{}" lines-valid="1" lines-covered="1" line-rate="1" branches-valid="7" '
    'branches-covered="{}" branch-rate="{}"'
)
#: 3796 of 4172 lines with the rate as gocover-cobertura divides it, in 32 bits.
SINGLE = 'lines-valid="4172" lines-covered="3796" line-rate="{}"'
MANY_LINES = "".join(
    (HIT if number <= 3796 else MISSED).format(number) for number in range(1, 4173)
)
#: 57 of 100 lines. coverlet cuts 56.99999999999999 to 56.99 and divides by 100.
FLOOR = 'lines-valid="100" lines-covered="{}" line-rate="{}"'
HUNDRED = "".join(
    (HIT if number <= 57 else MISSED).format(number) for number in range(1, 101)
)
TEN = 'lines-valid="11" lines-covered="10" line-rate="{}"'
TEN_LINES = "".join(
    (HIT if number <= 10 else MISSED).format(number) for number in range(1, 12)
)
GCOVR_JACOCO = (
    "<!DOCTYPE report SYSTEM 'https://www.jacoco.org/jacoco/trunk/coverage/"
    'report.dtd\'><report name="GCOVR report"/>'
)
SEVEN_LINES = "".join(
    (HIT if number <= 7 else MISSED).format(number) for number in range(1, 13)
)
COVERLET = HIT.format(1).replace("/>", ' branch="False"/>')
UNSURE = '<line number="1" hits="1" condition-coverage="half"/>'
WAYS = '<line number="1" hits="1" branch="true" condition-coverage="50% (1/2)"/>'
INSTRUCTIONS = '<counter type="INSTRUCTION" missed="1" covered="3"/>'
RAN = '<counter type="{}" missed="0" covered="1"/>'
METHOD = f'<method name="m" desc="()V">{INSTRUCTIONS}{RAN.format("METHOD")}</method>'
SOURCE = '<sourcefile name="C.java"><line nr="1" mi="1" ci="3"/></sourcefile>'
TOTALS = INSTRUCTIONS + RAN.format("LINE") + RAN.format("METHOD")
IGNORED = '<counter type="COMPLEXITY" missed="1" covered="1"/>'
LINES = '<counter type="LINE" missed="1" covered="2"/>'


def cobertura(root: str = 'line-rate="0"', inside: str = "") -> str:
    """Return a made-up Cobertura report: root attributes and lines of a class."""
    one = f'<class filename="a.py"><lines>{inside}</lines></class>'
    packages = f"<packages><package><classes>{one}</classes></package></packages>"
    return f"<coverage {root}>{packages}</coverage>"


def below(folders: str, name: str, *hits: int) -> str:
    """Return a made-up Cobertura report of one file below its source folders."""
    sources = "".join(f"<source>{folder}</source>" for folder in folders.split())
    lines = "".join(
        f'<line number="{number}" hits="{ran}"/>' for number, ran in enumerate(hits, 1)
    )
    one = f'<class filename="{name}"><lines>{lines}</lines></class>'
    packages = f"<packages><package><classes>{one}</classes></package></packages>"
    return (
        f'<coverage line-rate="0.5"><sources>{sources}</sources>{packages}</coverage>'
    )


def jacoco(inside: str, root: str = "report") -> str:
    """Return a made-up JaCoCo report with the declaration JaCoCo writes."""
    doctype = f'<!DOCTYPE {root} PUBLIC "-//JACOCO//DTD Report 1.1//EN" "report.dtd">'
    return f'<?xml version="1.0"?>{doctype}<report name="r">{inside}</report>'


def one_class(source: str = 'sourcefilename="C.java"', inside: str = METHOD) -> str:
    """Return a made-up JaCoCo package with one class."""
    one = f'<class name="p/C" {source}>{inside}</class>'
    return f'<package name="p">{one}{SOURCE}</package>'


UNREADABLE = [
    ("<testsuites/>", "XML with the root <testsuites> is no coverage report"),
    ('<coverage clover="4.4"/>', "this is a Clover report, which is not read yet"),
    # Another tool's <coverage> or <report> is no report of nothing.
    ("<coverage><project/></coverage>", "no Cobertura report: <coverage> with a"),
    ("<report><table/></report>", "no JaCoCo report: it holds <table>"),
    (cobertura()[:40], "not well-formed XML"),
    (cobertura(inside="<a>" * 70 + "</a>" * 70), "elements nested deeper than 64"),
    (ENTITY + "<coverage>&x;</coverage>", "a DOCTYPE that is not the format's own"),
    (FOREIGN, "a DOCTYPE that is not the format's own"),
    (jacoco("", root="coverage"), "a DOCTYPE that is not the format's own"),
    (cobertura('line-rate="1" lines-valid="2"'), "lines-covered is not a whole number"),
    (
        cobertura('line-rate="1" lines-valid="2" lines-covered="3"'),
        "lines: the root says 3 covered of 2",
    ),
    (
        cobertura('lines-valid="2" lines-covered="1" line-rate="0.9"'),
        "lines: 90% does not fit 1 of 2",
    ),
    (cobertura('line-rate="1.5"'), "line-rate is no percentage from 0 to 100"),
    (cobertura('line-rate="half"'), "line-rate is not a number"),
    (cobertura('line-rate="1e999999999"'), "line-rate is not a number"),
    (cobertura(inside='<line number="x" hits="1"/>'), "number of a line is not"),
    # The root's figures are compared with the lines of the classes.
    (
        cobertura(ALL.format(100), '<line number="1" hits="0"/>'),
        "the lines of the classes says 0 of 1, and elsewhere the file says 100 of 100",
    ),
    (
        cobertura(
            ALL.format(1) + 'branches-valid="10" branches-covered="4"', HIT.format(1)
        ),
        "branches: the lines of the classes says 0 of 0, and elsewhere the file says 4",
    ),
    (
        cobertura(ALL.format(1), UNSURE),
        "condition-coverage of a line is not like 50% (1/2)",
    ),
    # A class inside a class would give its lines to either of them.
    (
        cobertura(inside='</lines><class filename="b.py"/><lines>'),
        "a class inside a class",
    ),
    # Only the noise of a binary fraction is dropped, never a rate that is wrong.
    (
        cobertura(SEVEN.replace("0.58", "0.68"), SEVEN_LINES),
        "lines: 68.32999999999999% does not fit 7 of 12",
    ),
    # Istanbul counts branches that no line names, and never fewer than they name.
    (
        cobertura(ISTANBUL.format("0.1", 0, 0), WAYS),
        "branches: the lines of the classes says 1 of 2, and elsewhere the file says "
        "0 of 7",
    ),
    (
        cobertura(ISTANBUL.format("0.1", 7, 1), WAYS),
        "branches: the lines of the classes says 1 of 2, and elsewhere the file says "
        "7 of 7",
    ),
    (
        cobertura(ISTANBUL.format("1.9", 5, "0.7142"), WAYS),
        "branches: the lines of the classes says 1 of 2, and elsewhere the file says "
        "5 of 7",
    ),
    # coverlet counts a line again for another class, and not twice in one.
    (
        cobertura(ALL.format(2), COVERLET * 2),
        "lines: the lines of the classes says 1 of 1, and elsewhere the file says "
        "2 of 2",
    ),
    (
        cobertura(ALL.format(0).replace('"1"', '"0"'), HIT.format(1)),
        "lines: the lines of the classes says 1 of 1, and elsewhere the file says "
        "0 of 0",
    ),
    # A number beside the one that 32 bits give is a wrong rate.
    (
        cobertura(SINGLE.format("0.90987523"), MANY_LINES),
        "lines: 90.987523% does not fit 3796 of 4172",
    ),
    # One hundredth below coverlet's binary cut is a wrong rate.
    (
        cobertura(FLOOR.format(57, "0.5698"), HUNDRED),
        "lines: 56.98% does not fit 57 of 100",
    ),
    # What looks like a binary fraction and is not coverlet's is a wrong rate.
    (
        cobertura(TEN.format("0.9000000000000001"), TEN_LINES),
        "lines: 90.00000000000001% does not fit 10 of 11",
    ),
    (
        cobertura(ALL.format(1), WAYS.replace("(1/2)", "(5/2)")),
        "condition-coverage of a line is not like 50% (1/2)",
    ),
    # Istanbul's NaN is 0 divided by 0, and nothing else.
    (
        cobertura('line-rate="NaN" lines-valid="1" lines-covered="1"', HIT.format(1)),
        "line-rate is NaN for 1 of 1",
    ),
    (
        GCOVR_JACOCO,
        "gcovr's JaCoCo report does not say which lines ran. Use gcovr's Cobertura",
    ),
    (jacoco('<counter type="LINE" missed="x" covered="1"/>'), "missed LINE is not"),
    # JaCoCo's totals are compared with its lines and its methods.
    (jacoco(LINES), "the lines of the source files says 0 of 0, and elsewhere the"),
    (jacoco(INSTRUCTIONS), "instructions: the methods says 0 of 0, and elsewhere"),
    (jacoco(one_class() + one_class() + TOTALS), "functions: the methods says 2 of 2"),
]
NOTHING = [
    (cobertura('lines-valid="0" lines-covered="0" line-rate="0"'), "cobertura"),
    # A rate of exactly 0 or 1 without a line is what tools write for no code.
    ('<coverage line-rate="0"/>', "cobertura"),
    ('<coverage line-rate="1.0" branch-rate="1.0"/>', "cobertura"),
    # A comment before the root element changes nothing.
    ('<!-- by <tool> --><coverage line-rate="0"/>', "cobertura"),
    (jacoco('<sessioninfo id="s" start="1" dump="2"/>'), "jacoco"),
    ("<!-- <coverage> --><report/>", "jacoco"),
]
COUNTED: list[tuple[str, sample.Figures]] = [
    # Without counts in the root the lines are counted; a rate alone is kept.
    (
        cobertura(
            'line-rate="0.5" branch-rate="0.25"',
            HIT.format(1) + '<line number="2" hits="0"/>',
        ),
        {"lines": (1, 2, "50"), "branches": (None, None, "25")},
    ),
    (cobertura('line-rate="0.8125"'), {"lines": (None, None, "81.25")}),
    (cobertura('line-rate="1.234e-05"'), {"lines": (None, None, "0.001234")}),
    # gcovr names the DTD by its place in Cobertura's repository.
    (GCOVR + cobertura('line-rate="0.8125"'), {"lines": (None, None, "81.25")}),
    # Istanbul names a line where a statement begins, and counts every branch.
    (
        cobertura(ISTANBUL.format("0.1", 5, "0.7142000000000001"), WAYS),
        {"lines": (1, 1, "100"), "branches": (5, 7, "71.42")},
    ),
    # gocover-cobertura divides in 32 bits, so its last digits are off.
    (cobertura(SINGLE.format("0.90987533"), MANY_LINES), {"lines": (3796, 4172, None)}),
    # coverlet writes 58.33 % as a binary fraction; a long rate that fits stays.
    (cobertura(SEVEN, SEVEN_LINES), {"lines": (7, 12, "58.33")}),
    (
        cobertura(
            'lines-valid="3" lines-covered="2" line-rate="0.6666666666666666"',
            HIT.format(1) + HIT.format(2) + MISSED.format(3),
        ),
        {"lines": (2, 3, "66.66666666666666")},
    ),
    # coverlet cuts 57 % to 56.99 %, as it calculates in binary: the counts decide.
    (
        cobertura(FLOOR.format(57, "0.5699000000000001"), HUNDRED),
        {"lines": (57, 100, None)},
    ),
    # Older versions of Istanbul divide 0 branches by 0.
    (
        cobertura(ALL.format(1) + NO_BRANCHES.replace('"1.0"', '"NaN"'), HIT.format(1)),
        {"lines": (1, 1, "100")},
    ),
    # A rate that is cut to one decimal is that of 10 of 11.
    (cobertura(TEN.format("0.9"), TEN_LINES), {"lines": (10, 11, "90")}),
    (
        cobertura(ALL.format(1), HIT.format(1).replace('"1"/>', '"9999999999"/>')),
        {"lines": (1, 1, "100")},
    ),
    # kcov's 0 branches of 0 are no figure beside real lines.
    (
        cobertura(ALL.format(3) + NO_BRANCHES, "".join(map(HIT.format, (1, 2, 3)))),
        {"lines": (3, 3, "100")},
    ),
    # A line that is listed twice is one line; its branches are counted once.
    (
        cobertura(ALL.format(1) + HALF, WAYS + WAYS),
        {"lines": (1, 1, "100"), "branches": (1, 2, "50")},
    ),
    # JaCoCo: its own totals; complexity and classes are no metric.
    (
        jacoco(one_class() + TOTALS + IGNORED),
        {
            "lines": (1, 1, None),
            "functions": (1, 1, None),
            "instructions": (3, 4, None),
        },
    ),
    # A class without the name of its source file has no lines but its counter.
    (
        jacoco(
            one_class("", METHOD + LINES).replace(SOURCE, "")
            + LINES
            + INSTRUCTIONS
            + RAN.format("METHOD")
        ),
        {
            "lines": (2, 3, None),
            "functions": (1, 1, None),
            "instructions": (3, 4, None),
        },
    ),
]


@pytest.mark.parametrize(("text", "reason"), UNREADABLE)
def test_an_xml_file_that_cannot_be_trusted_gives_a_reason_and_no_number(
    text: str, reason: str
) -> None:
    """Foreign, cut off, unsafe and contradictory reports are unreadable."""
    sample.refused(text, reason)


@pytest.mark.parametrize(("text", "form"), NOTHING)
def test_an_xml_report_of_no_code_is_nothing_to_measure(text: str, form: str) -> None:
    """0 lines of 0 with a rate of 0 is no coverage of 0%."""
    sample.nothing(text, form)


@pytest.mark.parametrize(("text", "expected"), COUNTED)
def test_cobertura_and_jacoco_are_counted_as_they_define_themselves(
    text: str, expected: sample.Figures
) -> None:
    """Every figure is read or counted from what the file says, and nothing else."""
    sample.counted(text, expected)


@pytest.mark.parametrize(
    ("first", "second", "merged"),
    [
        # One folder, one name: the same file in two shards.
        (("/w/a", "util.py"), ("/w/a", "util.py"), (2, 2)),
        # Two packages of a workspace that each hold a util.py are two files.
        (("/w/a", "util.py"), ("/w/b", "util.py"), (2, 4)),
        # coverlet names the root and the whole path, coverage.py the folder.
        (("/", "w/a/util.py"), ("/w/a", "util.py"), (2, 2)),
        (("C:\\w\\a\\", "util.py"), ("C:\\w\\a", "util.py"), (2, 2)),
        # A folder that is no path from a root, as gcovr's ".", adds nothing.
        ((".", "a/util.py"), ("", "a/util.py"), (2, 2)),
        # A name that starts at a root is below no folder.
        (("/x", "/w/a/util.py"), ("/y", "/w/a/util.py"), (2, 2)),
    ],
)
def test_a_cobertura_file_is_named_below_the_source_folder_of_its_report(
    first: tuple[str, str], second: tuple[str, str], merged: tuple[int, int]
) -> None:
    """Each shard covers another line; a name alone does not make two files one."""
    together = sample.shards(below(*first, 1, 0), below(*second, 0, 1), root="/w")
    assert_that(together.reason).is_none()
    assert_that(sample.figures(together)).is_equal_to({"lines": (*merged, None)})


def test_a_report_with_several_source_folders_is_read_and_is_no_shard() -> None:
    """Nobody can tell below which folder a name is, so two such reports stay apart."""
    report = below("/w/a /w/b", "util.py", 1, 0)
    sample.counted(report, {"lines": (1, 2, "50")})
    together = sample.shards(report, report, root="/w")
    assert_that(together.metrics).is_none()
    assert_that(together.reason).is_equal_to(
        "2 files: 2 cobertura files cannot be merged: a report names its files "
        "below 2 source folders, so one name can be two files. Merge the tool's "
        "own data and hand in one report."
    )
