# SPDX-License-Identifier: MIT
"""What a reader learns about a failure: all the tool said, without the stack (#2123).

The messages are those of the recorded runs in ``tests/fixtures``. Each is compared
as a whole, so a line that is lost, added or indented in another way fails.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
import report_build as sample
import report_samples as samples
from assertpy import assert_that
from report import declare, merge, render, tested, view
from report.readers import messages

EXPECT = "expect(received).toBe(expected)"
VALUES = "\n\nExpected: 5\nReceived: 4"
JEST = f"Error: {EXPECT} // Object.is equality{VALUES}"
VITEST = "AssertionError: expected 4 to be 5 // Object.is equality"
RUST = (
    "thread 'adds_wrongly' (119) panicked at tests/mixed.rs:15:5:\n"
    "assertion `left == right` failed\n  left: 4\n right: 5"
)
PYTEST = "assert 4 == 5\n +  where 4 = add(2, 2)"
NODE = "Expected values to be strictly equal:\n\n4 !== 5"
WHOLE = {
    "runners/bun-test/failed/junit.xml": f"{EXPECT}{VALUES}",
    "runners/go/failed/go-test.json": "    calc_test.go:22: expected 5, got 4",
    "runners/go/failed/junit.xml": "    calc_test.go:22: expected 5, got 4",
    "runners/jest/failed/jest-report.json": JEST,
    "runners/jest/failed/junit.xml": JEST,
    "runners/nextest/failed/junit.xml": RUST,
    "runners/node-test/failed/junit.xml": NODE,
    "runners/node-test/failed/results.tap": NODE,
    "runners/playwright/failed/junit.xml": (
        f"    Error: {EXPECT} // Object.is equality\n\n"
        "    Expected: 5\n    Received: 4"
    ),
    "runners/playwright/failed/playwright-report.json": JEST,
    "runners/pytest/failed/junit.xml": PYTEST,
    "runners/pytest/failed/pytest-report.json": PYTEST,
    "runners/swift-testing/failed/junit-swift-testing.xml": (
        "Expectation failed: (add(2, 2) → 4) == 5 (error)"
    ),
    "runners/vitest/failed/junit.xml": (
        f"{VITEST}\n\n- Expected\n+ Received\n\n- 5\n+ 4"
    ),
    # Vitest's JSON report holds no difference.
    "runners/vitest/failed/vitest-report.json": VITEST,
    "report-readers/samples/dotnet.xml": (
        "Assert.Equal() Failure: Values differ\nExpected: 1\nActual:   2"
    ),
    "report-readers/samples/gotestsum.xml": "    calc_test.go:9: bad\n        second",
    "report-readers/samples/gradle-retry.xml": (
        "org.opentest4j.AssertionFailedError: expected: <5> but was: <4>"
    ),
    "report-readers/samples/mocha-xunit.xml": (
        "4 == 5\n\n      + expected - actual\n\n      -4\n      +5\n      \n"
        "AssertionError [ERR_ASSERTION]: 4 == 5"
    ),
    "report-readers/samples/phpunit.xml": "Failed asserting that 4 is identical to 5.",
    "report-readers/samples/pytest.xml": (
        "AssertionError: assert 'x[1]' == 'a b'\n  \n  - a b\n  + x[1]"
    ),
    "report-readers/samples/rspec.xml": (
        "  expected: 5\n       got: 4\n\n  (compared using ==)"
    ),
    "report-readers/samples/unittest.xml": "4 != 5",
}


@pytest.mark.parametrize("name", WHOLE)
def test_the_first_failure_of_every_tool_is_whole(name: str) -> None:
    """Blank lines and indentation stay, colours and the stack go."""
    test = samples.read(samples.FIXTURES / name).tests.failed.tests[0]
    assert_that(test.message).is_equal_to(WHOLE[name])
    assert_that(test.cut).is_empty()


def test_a_file_that_did_not_load_says_why() -> None:
    """pytest's short form is "collection failure"; Python writes the reason last."""
    lost = "ModuleNotFoundError: No module named"
    for name in ("junit.xml", "pytest-report.json"):
        path = samples.RUNNERS / "pytest/import-error" / name
        error = samples.read(path).tests.errors.tests[0]
        assert_that(error.message).is_equal_to(f"{lost} 'module_that_does_not_exist'")
    errors = samples.read(samples.FOLDER / "unittest.xml").tests.errors.tests
    assert_that(errors[0].message).is_equal_to(
        f"Failed to import test module: test_broken_import\n{lost} 'nope_missing'"
    )
    jest = samples.read(samples.FOLDER / "jest-suite-error.xml").tests.errors.tests[0]
    assert_that(jest.message).contains("\n      - Use Node v24.9+ where Jest supports")
    assert_that(jest.message).does_not_contain("createRequireEsmError")


@pytest.mark.parametrize(
    "text",
    [
        "at least 3 (of 5) were expected",
        "  at 5 o'clock\n  at noon (local time)",
        "wrong table:\n | a | b |\n | 1 | 2 |",
        "list:\n  1 | one\n  2 | two",
        "see /etc/hosts:3\nand go on",
        "● is a bullet, not a title",
        "Traceback (most recent call last): was not expected",
    ],
)
def test_a_text_that_only_looks_like_a_stack_stays(text: str) -> None:
    """Nothing of a message may be lost for a likeness."""
    assert_that(messages.whole(text)).is_equal_to(text)


@pytest.mark.parametrize(
    ("message", "text", "kept"),
    [
        ("boom", "E: boom\nmore\n    at f (/a.js:1:2)", "E: boom\nmore"),
        ("boom", "E: boom\n    at f (/a.js:1:2)", "boom"),
        ("boom", "the log\nE: boom\nmore", "boom"),
        ("boom", "", "boom"),
        ("a\nb", "a\nb\nc", "a\nb\nc"),
    ],
)
def test_one_field_is_taken_and_never_both(message: str, text: str, kept: str) -> None:
    """The long form counts only when it begins with the short one and says more."""
    assert_that(messages.fuller(message, text)).is_equal_to(kept)


@pytest.mark.parametrize(
    ("message", "line"),
    [
        (RUST, "assertion `left == right` failed"),
        (NODE, "4 !== 5"),
        (JEST, f"Error: {EXPECT} // Object.is equality"),
        ("    calc_test.go:37: first attempt", "first attempt"),
        ("only this:", "only this:"),
    ],
)
def test_the_one_line_of_a_table_is_the_useful_one(message: str, line: str) -> None:
    """A line that ends in a colon only introduces the next one."""
    test = tested.Test(id="t", message=message, attempts=2)
    named = tested.Named(tests=(test,), omitted=0)
    tests = replace(sample.counted(1, flaky=1), flaky=named)
    report = render.render(view.line_up([sample.record(tests)]))
    row = next(one for one in report.splitlines() if one.startswith("| `t` |"))
    assert_that(row.replace("`", "")).contains(f"| {line.replace('`', '')} | 2 |")
    assert_that(report).contains("| Test | Error | Attempts |")


def failing(name: str, message: str) -> Any:
    """Return the record of a job of a matrix in which one test failed."""
    test = tested.Test(id="t", message=message)
    named = tested.Named(tests=(test,), omitted=0)
    return sample.leg(name, ("1", "2"), replace(sample.counted(1, 1), failed=named))


@pytest.mark.parametrize(
    ("first", "second", "same"),
    [
        (RUST, RUST.replace("(119)", "(4525)"), True),
        ("no file …/pytest-0/a.txt", "no file …/pytest-7/b.txt", True),
        ("<Foo object at 0x10b7>", "<Foo object at 0x7ffd>", True),
        ("server with pid 41 ended", "server with pid 987 ended", True),
        ("expected 7 pieces", "expected 8 pieces", False),
        ("port 41 is used", "port 42 is used", False),
        ("in src/a.py", "in src/b.py", False),
    ],
)
def test_only_what_varies_by_itself_is_left_out(
    first: str, second: str, same: bool
) -> None:
    """A value of the test is never one of them: another number is another failure."""
    found = merge.joined([failing("1", first), failing("2", second)])
    assert_that(found).is_length(1 if same else 2)
    assert_that(found[0].test.message).is_equal_to(first)


@pytest.mark.parametrize(
    "piece",
    ["\n", " ", "\n ", " |", "at ", "    at a.b(", "a:1:", "● ", "/a:1\n", "(1"],
)
def test_a_huge_text_does_not_stop_a_reader(piece: str) -> None:
    """The text comes from the tested project; each pattern looks at it once."""
    text = f"boom\n{piece * 200_000}x"
    assert_that(messages.fuller("boom", text)).starts_with("boom")


def test_the_limit_is_for_the_whole_message() -> None:
    """2,000 characters of all lines together, and the entry says that it is cut."""
    raw = (samples.RUNNERS / "nextest/failed/junit.xml").read_text("utf-8")
    long = raw.replace("  left: 4\n", f"  left: {'4' * declare.LONG}\n")
    test = samples.text("junit", long).tests.failed.tests[0]
    assert_that(test.message).is_length(declare.LONG).starts_with(
        "thread 'adds_wrongly'"
    )
    assert_that(test.cut).is_equal_to(("message",))
