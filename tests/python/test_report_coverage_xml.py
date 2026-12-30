# SPDX-License-Identifier: MIT
"""Rare and broken coverage files in XML: Cobertura and JaCoCo (#2123).

Made up and small, beside the real files of ``test_report_coverage_readers.py``:
declarations that must never be followed, figures that contradict themselves, a
total of 0, and a rate that is the only figure of a report.
"""

from __future__ import annotations

import pytest
import report_coverage as sample

ENTITY = '<!DOCTYPE coverage [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
FOREIGN = '<!DOCTYPE coverage SYSTEM "http://example.test/x.dtd"><coverage/>'
KCOV = 'lines-valid="3" lines-covered="3" line-rate="1.0" '
NO_BRANCHES = 'branches-valid="0" branches-covered="0" branch-rate="1.0"'
COUNTERS = (
    '<counter type="INSTRUCTION" missed="1" covered="3"/>'
    '<counter type="COMPLEXITY" missed="1" covered="1"/>'
    '<counter type="CLASS" missed="0" covered="1"/>'
)


def cobertura(root: str = "", inside: str = "") -> str:
    """Return a made-up Cobertura report: root attributes and lines of a class."""
    one = f'<class filename="a.py"><lines>{inside}</lines></class>'
    packages = f"<packages><package><classes>{one}</classes></package></packages>"
    return f"<coverage {root}>{packages}</coverage>"


def jacoco(inside: str, root: str = "report") -> str:
    """Return a made-up JaCoCo report with the declaration JaCoCo writes."""
    doctype = f'<!DOCTYPE {root} PUBLIC "-//JACOCO//DTD Report 1.1//EN" "report.dtd">'
    return f'<?xml version="1.0"?>{doctype}<report name="r">{inside}</report>'


UNREADABLE = [
    ("<testsuites/>", "XML with the root <testsuites> is no coverage report"),
    ('<coverage clover="4.4"/>', "this is a Clover report, which is not read yet"),
    ("<!-- <coverage> --><other/>", "the root element is not Cobertura's <coverage>"),
    ("<!-- <report> --><other/>", "the root element is not JaCoCo's <report>"),
    (cobertura()[:40], "not well-formed XML"),
    (cobertura(inside="<a>" * 70 + "</a>" * 70), "elements nested deeper than 64"),
    (ENTITY + "<coverage>&x;</coverage>", "a DOCTYPE that is not the format's own"),
    (FOREIGN, "a DOCTYPE that is not the format's own"),
    (jacoco("", root="coverage"), "a DOCTYPE that is not the format's own"),
    (cobertura('lines-valid="2"'), "lines-covered is not a whole number"),
    (cobertura('lines-valid="2" lines-covered="3"'), "lines: 3 covered of 2"),
    (
        cobertura('lines-valid="2" lines-covered="1" line-rate="0.9"'),
        "lines: 90% does not fit 1 of 2",
    ),
    (cobertura('line-rate="1.5"'), "line-rate is no percentage from 0 to 100"),
    (cobertura('line-rate="half"'), "line-rate is not a number"),
    (cobertura(inside='<line number="x" hits="1"/>'), "number of a line is not"),
    (jacoco('<counter type="LINE" missed="x" covered="1"/>'), "missed LINE is not"),
]
NOTHING = [
    (cobertura('lines-valid="0" lines-covered="0" line-rate="0"'), "cobertura"),
    (jacoco('<sessioninfo id="s" start="1" dump="2"/>'), "jacoco"),
]
COUNTED: list[tuple[str, sample.Figures]] = [
    # Without counts in the root the lines are counted; a rate alone is kept.
    (
        cobertura(
            'line-rate="0.5" branch-rate="0.25"',
            '<line number="1" hits="2"/><line number="2" hits="0"/>',
        ),
        {"lines": (1, 2, None), "branches": (None, None, "25")},
    ),
    (cobertura('line-rate="0.8125"'), {"lines": (None, None, "81.25")}),
    (cobertura('line-rate="1.234e-05"'), {"lines": (None, None, "0.001234")}),
    # kcov's 0 branches of 0 are no figure beside real lines.
    (cobertura(KCOV + NO_BRANCHES), {"lines": (3, 3, "100")}),
    # JaCoCo: only its own totals; complexity and classes are no metric.
    (jacoco(COUNTERS), {"instructions": (3, 4, None)}),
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
