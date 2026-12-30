# SPDX-License-Identifier: MIT
"""The structure of JUnit XML and its totals, which are only a check (#2123)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import report_samples as samples
from assertpy import assert_that
from report.readers import junit_totals, junit_tree, values

OLD = samples.FIXTURES / "junit" / "reader"
REAL = sorted([*samples.FOLDER.glob("*.xml"), *samples.RUNNERS.glob("*/*/*.xml")])
REAL = [
    path
    for path in REAL
    if path.parent.name != "project" and not path.name.startswith(samples.COVERAGE)
]


def _check(raw: bytes) -> Any:
    """Check the totals of a file."""
    return junit_totals.check(junit_tree.parse(raw))


def _refusal(raw: bytes) -> str:
    """Return why a file is refused."""
    with pytest.raises(values.Unreadable) as caught:
        _check(raw)
    return str(caught.value)


def _suite(cases: str, **totals: int) -> bytes:
    """Return a file with one suite."""
    attrs = "".join(f' {key}="{value}"' for key, value in totals.items())
    return f'<testsuite name="s"{attrs}>{cases}</testsuite>'.encode()


@pytest.mark.parametrize("path", REAL, ids=[path.name for path in REAL])
def test_every_real_file_passes_the_check(path: Path) -> None:
    """Each accepted difference is one that a real tool makes."""
    assert_that(_check(path.read_bytes()).suite.attrs).is_type_of(dict)


def test_the_way_a_suite_is_read_follows_from_its_totals() -> None:
    """The same test cases mean a retry, a todo or nothing, by what is counted."""
    twice = "<testcase name='a' time='1'/><testcase name='a' time='1'/>"
    assert_that(_check(_suite(twice, tests=2)).reading.reruns).is_false()
    assert_that(_check(_suite(twice, tests=1)).reading.reruns).is_true()
    idle = "<testcase name='a' time='0'/><testcase name='b' time='0'/>"
    todo = _check(_suite(idle, tests=1, skipped=0)).reading.todo
    assert_that(todo).is_equal_to(1)
    assert_that(_refusal(_suite(idle, tests=1))).contains("tests=1 but")


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("totals-disagree.xml", "counted and not in the report"),
        ("failures-disagree.xml", "failures=0 but the report holds 1"),
        ("teardown-xfail-one-too-many.xml", "tests=5 but the report holds 2"),
        ("pytest-teardown-skip.xml", "tests=2 but the report holds 1"),
        ("count-too-long.xml", "tests is not a whole number"),
        ("truncated.xml", "not well-formed XML"),
        ("wrong-root.xml", "root element <report>"),
        ("entity-bomb.xml", "DOCTYPE or an entity"),
        ("external-entity.xml", "DOCTYPE or an entity"),
        ("parameter-entity.xml", "DOCTYPE or an entity"),
        ("undeclared-entity.xml", "not well-formed XML"),
        ("other-encoding.xml", "an encoding other than UTF-8"),
    ],
)
def test_real_corruption_is_refused(name: str, reason: str) -> None:
    """The reason says what does not fit."""
    assert_that(_refusal((OLD / name).read_bytes())).contains(reason)


@pytest.mark.parametrize(
    "totals",
    [
        {"tests": 4, "failures": 1, "errors": 0, "skipped": 1},
        {"tests": 2, "failures": 1, "errors": 0, "skipped": 1},
        {"tests": 1, "failures": 1, "errors": 0, "skipped": 1},
        {"tests": 3, "failures": 2, "errors": 0, "skipped": 1},
        {"tests": 3, "failures": 0, "errors": 0, "skipped": 1},
        {"tests": 3, "failures": 1, "errors": 1, "skipped": 1},
        {"tests": 3, "failures": 1, "errors": 0, "skipped": 0},
        {"tests": 3, "failures": 1, "errors": 0, "skipped": 2},
    ],
)
def test_an_unknown_difference_is_refused(totals: dict[str, int]) -> None:
    """One passed, one failed and one skipped test, all with a time."""
    timed = 'time="0.1"'
    cases = (
        f"<testcase name='a' {timed}/>"
        f"<testcase name='b' {timed}><failure/></testcase>"
        f"<testcase name='c' {timed}><skipped/></testcase>"
    )
    right = {"tests": 3, "failures": 1, "errors": 0, "skipped": 1}
    assert_that(_check(_suite(cases, **right)).tests).is_equal_to(3)
    assert_that(_refusal(_suite(cases, **totals))).contains("but the report holds")


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("<testsuite>" * 40 + "</testsuite>" * 40, "nested deeper than 32"),
        ("<testsuite><p><testcase/></p></testsuite>", "outside a test suite"),
        (
            "<testsuite><testcase><testsuite/></testcase></testsuite>",
            "a test suite inside a test case",
        ),
    ],
)
def test_a_broken_structure_is_refused(text: str, reason: str) -> None:
    """Nothing is read from a file that is no list of suites."""
    assert_that(_refusal(text.encode())).contains(reason)


@pytest.mark.parametrize(
    ("limit", "least", "reason"),
    [
        ("MAX_FILE_BYTES", len(_suite("<testcase name='a'/>" * 2, tests=2)), "bytes"),
        ("MAX_CASES", 2, "test cases"),
    ],
)
def test_a_file_over_a_limit_is_refused(
    monkeypatch: pytest.MonkeyPatch, limit: str, least: int, reason: str
) -> None:
    """At the limit it is read; one more makes the file unreadable, never shorter."""
    raw = _suite("<testcase name='a'/>" * 2, tests=2)
    monkeypatch.setattr(junit_tree.xml, limit, least)
    assert_that(_check(raw).tests).is_equal_to(2)
    monkeypatch.setattr(junit_tree.xml, limit, least - 1)
    assert_that(_refusal(raw)).contains(f"than {least - 1} {reason}")
