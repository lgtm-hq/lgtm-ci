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
from report import declare, details, merge, render, tested, view
from report.given import Given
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
CLOSED = "the shop is closed\nat 09:00\nexpected: open\nactual: closed"
WHOLE = {
    "runners/node-test/message/junit.xml": CLOSED,
    "runners/node-test/message/results.tap": CLOSED,
    "runners/pytest/messages/junit.xml": f"ValueError: {CLOSED}",
    "runners/pytest/messages/pytest-report.json": f"ValueError: {CLOSED}",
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
        "Traceback (most recent call last):\n  a line of the log\nend",
        "the shop is closed\nat 09:00\nexpected: open",
        "at 09:00:15\nexpected: open",
        "at 12/31/2026 09:00:00\nexpected: open",
        "closed at\n  at noon (09:00:15)\nexpected: open",
        "❯ 09:00:15\nexpected: open",
        "calls:\n  at most(3)\nexpected: 4",
        "goroutine 7 [running]:\nwas not expected",
        "stack backtrace:\nwas not expected",
        "note: run with `RUST_BACKTRACE=1` or without",
        "   > 1 | one\n     2 | two\nexpected: 3",
        "Error Context: none\nRetry #1 was not expected",
    ],
)
def test_a_text_that_only_looks_like_a_stack_stays(text: str) -> None:
    """Nothing of a message may be lost for a likeness."""
    assert_that(messages.without_stack(text)).is_equal_to(text)


JS = "    at f (/a.js:1:2)\n    at new Promise (<anonymous>)\n    at /b.js:3:4\n"
GO = "goroutine 7 [running]:\nmain.f(0x1)\n\t/a.go:3 +0x1d\nmain.main()\n\t/a.go:9\n"
RUST_STACK = (
    "stack backtrace:\n   0: begin_panic\n             at /rustc/std.rs:5:1\n"
    "   1: calc::f\n             at ./src/lib.rs:3:5\n"
    "note: Some details are omitted, run with `RUST_BACKTRACE=full` for a verbose "
    "backtrace.\n"
)
PYTHON = (
    'Traceback (most recent call last):\n  File "/a.py", line 3, in f\n    g()\n'
    '    ~^^\n  File "/a.py", line 5, in g\n    raise E\n'
)


@pytest.mark.parametrize(
    "stack",
    [
        JS,
        "\tat a.B.c(B.java:3)\n\tat java.base/d.E.f(Unknown Source)\n",
        "   at A.B(Int32 c) in /src/B.cs:line 3\n   at System.C.D(Object e)\n",
        " ❯ f /a.test.js:1:2\n ❯ b.js:3:4\n",
        GO,
        RUST_STACK,
        PYTHON,
        "    5 | f();\n  > 6 |   g();\n      |   ^\n    7 | h();\n",
    ],
)
def test_the_stack_goes_and_what_follows_it_stays(stack: str) -> None:
    """The error that caused this one, or a value, can stand below the stack."""
    text = f"boom\n{stack}Caused by: bang\n{stack}at 09:00"
    assert_that(messages.without_stack(text)).is_equal_to(
        "boom\nCaused by: bang\nat 09:00"
    )


@pytest.mark.parametrize("name", ["junit.xml", "pytest-report.json"])
def test_the_border_between_two_errors_stays(name: str) -> None:
    """Without it the message reads as if both were one error."""
    path = samples.RUNNERS / "pytest/import-chain" / name
    error = samples.read(path).tests.errors.tests[0]
    assert_that(error.message).is_equal_to(
        "KeyError: 'no such setting'\n\nThe above exception was the direct cause of "
        "the following exception:\n\nRuntimeError: the settings are broken"
    )


def test_what_pytest_shortened_is_whole_again() -> None:
    """Its JUnit attribute ends after 500 characters; the element has the rest."""
    folder = samples.RUNNERS / "pytest/messages"
    junit = samples.read(folder / "junit.xml").tests
    whole = samples.read(folder / "pytest-report.json").tests
    assert_that([(test.message, test.cut) for test in junit.failed.tests]).is_equal_to(
        [(test.message, ()) for test in whole.failed.tests]
    )
    assert_that(junit.failed.tests[2].message).ends_with("at the very end")
    assert_that(junit.errors.tests[0].message).is_equal_to(
        f'failed on setup with "{whole.errors.tests[0].message}"'
    )


def test_a_shortened_message_without_its_rest_is_marked() -> None:
    """With ``--tb=line`` the element does not have the error in a known form."""
    raw = (samples.RUNNERS / "pytest/messages/junit.xml").read_text("utf-8")
    tests = samples.text("junit", raw.replace("\nE  ", "\n#  ")).tests.failed.tests
    assert_that(tests[0].cut).is_empty()
    for test in tests[1:]:
        assert_that(test.message).ends_with("; full report in element text]")
        assert_that(test.cut).is_equal_to(("message",))


@pytest.mark.parametrize(
    ("message", "text", "kept"),
    [
        ("boom", "E: boom\nmore\n    at f (/a.js:1:2)", "E: boom\nmore"),
        ("boom", "E: boom\n    at f (/a.js:1:2)", "boom"),
        ("boom", "the log\nE: boom\nmore", "boom"),
        ("boom", "", "boom"),
        ("a\nb", "a\nb\nc", "a\nb\nc"),
        ("expected 10", "expected 100, but\ngot 5", "expected 10"),
        ("expected 10", "log\nexpected 100,\nbut got 5", "expected 10"),
        ("a b  c", "log\n  a b\n\n  c\nend", "  a b\n\n  c"),
        ("a b d", "log\n  a b\n\n  c\nend", "a b d"),
        (
            " ".join(["word"] * 430 + ["end"]),
            "log\n" + "\n".join(["word"] * 430 + ["end"]) + "\nmore",
            "\n".join(["word"] * 430 + ["end"]),
        ),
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
        ("<function f.<locals>.g at 0x10b7>", "<function f.<locals>.g at 0x7f>", True),
        ("server with pid 41 ended", "server with pid 987 ended", True),
        ("  left: 0x00\n right: 0x01", "  left: 0xFF\n right: 0x01", False),
        ("a fault at 0x00", "a fault at 0xFF", False),
        ("<register at 0x00>", "<register at 0xFF>", False),
        ("expected thread 1", "expected thread 2", False),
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
    [
        *("\n", " ", "\n ", " |", "at ", "    at a.b(", "a:1:", "● ", "/a:1\n", "(1"),
        *("at /", "/", ".a", "\nat (/a:1", "\n    at f (/a.js:1:2)", "\n❯ /"),
        *("\ngoroutine 1 [r]:\nf\n\t/a:1", "\nE   x", "\n> 1 |\n  | ^", "word\n"),
        *(
            "❯ /:1:1",
            "<function ",
            " object at 0x1",
            "\nstack backtrace:\n 0: a\n at /a:1",
        ),
        '\nTraceback (most recent call last):\n  File "a", line 1\n    b',
    ],
)
def test_a_huge_text_does_not_stop_a_reader(piece: str) -> None:
    """The text comes from the tested project; each pattern looks at it once."""
    text = f"boom\n{piece * 200_000}x"
    assert_that(messages.fuller("boom", text)).starts_with("boom")
    mark = "\n[+1 more line; full report in element text]"
    assert_that(messages.unshortened(f"{text}{mark}", text)[0]).is_not_empty()
    assert_that(messages.compared(text)).starts_with("boom")


def test_the_limit_is_for_the_whole_message() -> None:
    """2,000 characters of all lines together, and the entry says that it is cut."""
    raw = (samples.RUNNERS / "nextest/failed/junit.xml").read_text("utf-8")
    long = raw.replace("  left: 4\n", f"  left: {'4' * declare.LONG}\n")
    test = samples.text("junit", long).tests.failed.tests[0]
    assert_that(test.message).is_length(declare.LONG).starts_with(
        "thread 'adds_wrongly'"
    )
    assert_that(test.cut).is_equal_to(("message",))


def test_one_cut_message_marks_the_shared_entry() -> None:
    """Both jobs show the same 2,000 characters, and only one of them had no more."""
    full, longer = failing("1", "x" * declare.LONG), failing("2", "x" * declare.LONG)
    (test,) = longer.tests.failed.tests
    named = tested.Named(tests=(replace(test, cut=("message",)),), omitted=0)
    longer = replace(longer, tests=replace(longer.tests, failed=named))
    for order in ([full, longer], [longer, full]):
        found = merge.joined(order)
        assert_that(found).is_length(1)
        assert_that(found[0].legs).is_length(2)
        assert_that(found[0].test.cut).is_equal_to(("message",))


@pytest.mark.parametrize("kind", ["flaky", "expected_failures", "unexpected_passes"])
def test_a_reduced_record_has_the_line_a_table_shows(kind: str) -> None:
    """The caller wants no text in an artifact that the comment does not show."""
    test = tested.Test(id="t", message=JEST, attempts=2)
    named = tested.Named(tests=(test,), omitted=0)
    tests = replace(sample.counted(1, **{kind: 1}), **{kind: named})
    whole = sample.record(tests)
    sent = details.reduced(Given({"DETAILS": "comment"}), whole)
    (kept,) = getattr(sent.tests, kind).tests
    assert_that(kept.message).is_equal_to(f"Error: {EXPECT} // Object.is equality")
    assert_that(kept.cut).is_equal_to(("message",))
    shown = [render.render(view.line_up([one])) for one in (whole, sent)]
    assert_that(shown[1]).is_equal_to(shown[0])
