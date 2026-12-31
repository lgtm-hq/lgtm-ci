# SPDX-License-Identifier: MIT
"""Readers of TAP and of ``go test -json``, and places in a tool's text (#2123)."""

from __future__ import annotations

import json
import time
from typing import Any

import pytest
import report_samples as samples
from assertpy import assert_that
from report import declare, measured
from report.readers import places

PARTIAL = declare.TestsState.PARTIAL
PACKAGE = "example.com/p"


def _tap(*lines: str) -> Any:
    """Read a made-up stream."""
    return samples.text("tap", "\n".join(lines) + "\n")


def _go(*events: tuple[str, str | None, str], end: str | None = "pass") -> Any:
    """Read made-up events of one package: action, test and output."""
    listed = [{"Action": "start", "Package": PACKAGE}]
    for action, test, output in events:
        event = {"Action": action, "Package": PACKAGE, "Test": test, "Output": output}
        listed.append({key: value for key, value in event.items() if value})
    if end:
        listed.append({"Action": end, "Package": PACKAGE})
    return samples.text("go-json", "\n".join(map(json.dumps, listed)))


@pytest.mark.parametrize(
    ("lines", "reason"),
    [
        (["1..3", "ok 1 a", "ok 2 b"], "3 tests were planned and 2 reported"),
        (["1..1", "ok 1 a", "ok 2 b"], "1 tests were planned and 2 reported"),
        (["ok 1 a", "ok 2 b"], "the stream has no plan"),
        (["1..2", "ok 1 a", "Bail out! no disk"], "stopped early: no disk"),
        (["Bail out!"], "stopped early: Bail out!"),
        (["ok 1 - a", "  ---", "  type: 'test'"], "the stream has no plan"),
    ],
)
def test_a_stream_that_ends_early_is_partial(lines: list[str], reason: str) -> None:
    """The plan and ``Bail out!`` say that results are missing."""
    tests = _tap(*lines).tests
    assert_that(tests.state).is_equal_to(PARTIAL)
    assert_that(tests.reason).contains(reason)


def test_a_plan_is_kept_and_no_tests_have_their_reason() -> None:
    """``1..0 # SKIP`` is a run without tests."""
    tests = _tap("1..0 # SKIP no database").tests
    assert_that(tests.state).is_equal_to(declare.TestsState.NONE_FOUND)
    assert_that(tests.reason).is_equal_to("SKIP no database")
    plan = _tap("1..1", "ok 1 a").tests.plan
    assert_that((plan.planned, plan.reported)).is_equal_to((1, 1))


def test_todo_and_skip_are_no_passed_tests() -> None:
    """A todo that fails is expected to; it fails no run."""
    tests = _tap(
        "ok 1 - a # SKIP later",
        "ok 2 - b # TODO",
        "not ok 3 - c # TODO known bug",
        "ok 4 - d",
        "1..4",
    ).tests
    counts = tests.counts
    assert_that((counts.passed, counts.skipped)).is_equal_to((1, 2))
    assert_that([test.reason for test in tests.skipped.tests]).is_equal_to(
        ["later", "todo"]
    )
    assert_that(tests.expected_failures.tests[0].reason).is_equal_to("known bug")


def test_a_title_never_hides_a_failure() -> None:
    """BATS writes a ``#`` in a title as it is: these tests failed."""
    failed = _tap(
        "1..2", "not ok 1 parses # skip lines", "not ok 2 finds # TODO marks"
    ).tests.failed
    assert_that([test.name for test in failed.tests]).is_equal_to(
        ["parses # skip lines", "finds # TODO marks"]
    )


def test_bats_times_are_no_part_of_the_title() -> None:
    """Both forms are taken off; one that not every test has stays."""
    timed = _tap("1..2", "ok 1 a in 5ms", "not ok 2 b in 7ms")
    assert_that(timed.tests.failed.tests[0].name).is_equal_to("b")
    assert_that(timed.timing.duration_ms).is_equal_to(12)
    assert_that(timed.timing.measures).is_equal_to(declare.Clock.SUM_OF_TESTS)
    title = _tap("1..2", "ok 1 a", "not ok 2 stops in 7ms")
    assert_that(title.tests.failed.tests[0].name).is_equal_to("stops in 7ms")
    assert_that(title.timing).is_none()


def test_what_a_test_prints_is_not_read_as_a_result() -> None:
    """Only whole lines of TAP count, and colours do not matter."""
    tests = _tap("1..1", "okay then", " 1..9", "\x1b[32mok 1 a\x1b[0m").tests
    assert_that(tests.counts.total).is_equal_to(1)


@pytest.mark.parametrize(
    ("lines", "reason"),
    [
        (["hello"], "no TAP"),
        (["1..1", "1..1", "ok 1 a"], "two plans"),
        (["1..1", "not ok 1 - a.test.js {", "}"], "nested in braces"),
        (["    ok 1 - a", "    1..2", "ok 1 - b", "1..1"], "inner plan of 2 with 1"),
    ],
)
def test_what_is_no_tap_is_refused(lines: list[str], reason: str) -> None:
    """The reason says what is wrong."""
    tests = _tap(*lines).tests
    assert_that(tests.state).is_equal_to(declare.TestsState.UNREADABLE)
    assert_that(tests.reason).contains(reason)


def test_node_totals_are_a_check() -> None:
    """node:test writes how many tests there were; a cut stream is refused."""
    stream = (samples.FOLDER / "node.tap").read_text("utf-8")
    tests = samples.text("tap", stream.replace("# tests 9", "# tests 10")).tests
    assert_that(tests.reason).contains("# tests=10 but the report holds 9")


def test_go_attempts_in_one_run_and_in_a_later_one() -> None:
    """``-count`` cannot make a failure flaky; a second run of the package can."""
    twice = [("run", "T", ""), ("fail", "T", ""), ("run", "T", ""), ("pass", "T", "")]
    counted = _go(*twice, end="fail").tests
    assert_that(counted.counts.failed).is_equal_to(1)
    assert_that(counted.failed.tests[0].attempts).is_equal_to(2)
    retried = _go(*twice[:2], ("fail", None, ""), *twice[2:]).tests
    assert_that(retried.counts.flaky).is_equal_to(1)
    assert_that(retried.errors).is_none()


def test_go_stream_that_stops_is_partial() -> None:
    """A test without an end is not counted, and the package is named."""
    tests = _go(("run", "A", ""), ("pass", "A", ""), ("run", "B", ""), end=None).tests
    assert_that(tests.state).is_equal_to(PARTIAL)
    assert_that(tests.reason).is_equal_to(f"{PACKAGE} did not finish")
    assert_that(tests.counts.total).is_equal_to(1)


def test_go_test_that_ended_its_package_failed() -> None:
    """``os.Exit`` in a test leaves it without an end; it is what broke."""
    tests = _go(("run", "A", ""), end="fail").tests
    assert_that([test.id for test in tests.failed.tests]).is_equal_to(["A"])
    assert_that(tests.errors).is_none()


def test_go_message_is_what_go_marks_as_the_failure() -> None:
    """A log line before it is not the failure; the reason of a skip is the last."""
    events = [
        {"Action": "run"},
        {"Action": "output", "Output": "    a_test.go:3: just a log\n"},
        {
            "Action": "output",
            "Output": "    a_test.go:4: wrong\n",
            "OutputType": "error",
        },
        {"Action": "fail"},
    ]
    lines = [json.dumps({"Package": PACKAGE, "Test": "T"} | item) for item in events]
    lines.append(json.dumps({"Package": PACKAGE, "Action": "fail"}))
    test = samples.text("go-json", "\n".join(lines)).tests.failed.tests[0]
    assert_that((test.message, test.line)).is_equal_to(("    a_test.go:4: wrong", 4))


def test_go_packages_that_broke_are_errors_with_their_place() -> None:
    """A build error has its file and line, a broken ``TestMain`` what it said."""
    errors = samples.read(samples.FOLDER / "go-packages.json").tests.errors.tests
    assert_that([error.message for error in errors]).is_equal_to(
        [
            "main boom",
            'broken/b.go:2:23: cannot use "a" (untyped string constant) as int value '
            "in return statement",
        ]
    )
    assert_that((errors[1].file, errors[1].line)).is_equal_to(("broken/b.go", 2))


@pytest.mark.parametrize("line", ["# example.com/p", '{"Time": "x"}', "[]"])
def test_go_line_that_is_no_event_is_refused(line: str) -> None:
    """Build output mixed into the stream is named by its line."""
    good = json.dumps({"Action": "start", "Package": PACKAGE})
    tests = samples.text("go-json", f"{good}\n\n{line}\n").tests
    assert_that(tests.state).is_equal_to(declare.TestsState.UNREADABLE)
    assert_that(tests.reason).contains("line 3")


@pytest.mark.parametrize(
    ("text", "file", "names", "expected"),
    [
        ("at x (/w/src/calc.js:3:1)\nat /w/a.test.js:9:2", "", [], ("/w/a.test.js", 9)),
        ("t/test_a.py:3: in a\nt/test_a.py:7: E", "", ["t.test_a"], ("t/test_a.py", 7)),
        ("at s.ATest.b(ATest.java:21)", "", ["s.ATest"], ("ATest.java", 21)),
        ("at Lib.c(Lib.java:5)", "", ["s.ATest"], None),
        ("/w/node_modules/x/a.test.js:4:1", "", [], None),
        ("at N.A.B() in /w/A.cs:line 8", "", ["N.A"], ("/w/A.cs", 8)),
        ("helper.rb:2\nspec/a.rb:4", "./spec/a.rb", [], ("spec/a.rb", 4)),
        ("nothing here", "", ["a"], None),
    ],
)
def test_a_place_is_only_taken_from_the_tests_own_file(
    text: str, file: str, names: list[str], expected: object
) -> None:
    """A line in a helper or a library is not said to be the test's."""
    assert_that(places.spot(text, file, names)).is_equal_to(expected)


def test_one_very_long_line_does_not_stop_a_reader() -> None:
    """A test that prints a file in one line is read in no time."""
    for blob in ("a" * 1_000_000, "test file " * 50_000, "a." * 300_000):
        assert_that(places.spot(blob)).is_none()
        assert_that(places.bats_said(f"({blob}")).is_none()


def _short(*events: str) -> str:
    """Return events of the package p: an action, or an action and a test."""
    listed = []
    for event in events:
        action, _, test = event.partition(" ")
        listed.append(
            {"Action": action, "Package": "p"} | ({"Test": test} if test else {})
        )
    return "\n".join(map(json.dumps, listed))


PASS = '{"Action":"pass","Package":"p"}'
#: A suite that says a test in it failed, and has none.
SUITE = "  ---\n  type: 'suite'\n  failureType: 'subtestsFailed'\n  ...\n"
BUILD = '{"Action":"build-fail","ImportPath":"b"}\n{"Action":"pass","Package":"p"}'


@pytest.mark.parametrize(
    ("form", "raw", "reason"),
    [
        (
            "tap",
            "1..1\nok 1 - a\n  ---\n  x: 1\nnot ok 2 - boom\nBail out! crash\n",
            "the tests stopped early: crash",
        ),
        ("tap", "1..1\nok 1 - a\n    not ok 1 - sub\n", "1 inner test(s) have no test"),
        (
            "tap",
            "    ok 1 - m\n        not ok 1 - d\nok 1 - t\n1..1\n",
            "indented in a way no tool writes",
        ),
        ("tap", "    1..2\n    ok 1 - s\nok 1 - t\n1..1\n", "plan of 2 with 1"),
        ("tap", "1..1\nok 1 a\n  not ok b\n", "a line that is no test says"),
        ("tap", "ok 1 - a\n1..1\n# tests 1\n# fail 1\n", "# fail=1 but"),
        ("tap", f"ok 1 - a\n1..1\n# tests {10**12}\n", "# tests is not a whole number"),
        (
            "tap",
            "1..1\nok 1 - a\n  ---\n  not ok 2 - b\n  ...\n",
            "details of a test say",
        ),
        ("go-json", _short("start", "start", "pass"), "p did not finish"),
        ("go-json", _short("run T", "fail T", "pass T", "pass"), "T ended twice"),
        ("go-json", _short("run T", "pass"), "T did not end"),
        ("go-json", f'{PASS}\n{{"Action":"fail","Test":"T2"}}', "T2 has 'fail'"),
        (
            "go-json",
            f'{PASS}\n{{"Action":"fail","Package":""}}',
            "a package has 'fail'",
        ),
        (
            "tap",
            "not ok 1 - a\n1..1\n# tests 1\n# suites 0\n# pass 0\n# fail 2\n",
            "# fail=2 but the report holds 1",
        ),
        (
            "tap",
            "ok 1 - a # SKIP\n1..1\n# tests 1\n# suites 0\n# todo 0\n",
            "# todo=0 but the report holds 1",
        ),
    ],
)
def test_a_stream_that_hides_a_failure_is_open(
    form: str, raw: str, reason: str
) -> None:
    """The result is partial or unreadable, and the reason says why."""
    assert_that(samples.why_open(form, raw)).contains(reason)


@pytest.mark.parametrize(
    ("form", "raw", "failed", "errors"),
    [
        ("go-json", BUILD, 0, 1),
        ("go-json", _short("run T", "fail T", "pass T", "pass"), 1, 0),
        ("go-json", _short("start", "fail", "output"), 0, 1),
        ("tap", f"not ok 1 - s\n{SUITE}1..1\n", 0, 1),
    ],
)
def test_a_stream_names_a_failure_wherever_it_is(
    form: str, raw: str, failed: int, errors: int
) -> None:
    """It is a failed test or an error outside one, as the file has it."""
    assert_that(samples.failures(form, raw)).is_equal_to((failed, errors))


def test_what_mocha_says_about_a_failure_is_no_test() -> None:
    """It is indented by two spaces and can say ``ok`` or ``not ok``."""
    said = "  expected\n  ok\n  not ok\n"
    tests = _tap(f"not ok 1 a\n{said}1..1\n# tests 1\n# pass 0\n# fail 1").tests
    assert_that((str(tests.state), tests.counts.total)).is_equal_to(("counted", 1))


def test_large_streams_take_time_in_line_with_their_size() -> None:
    """No text is put together line by line, and nothing is read by recursion."""
    many = 80_000
    details = "  ---\n  error: |-\n" + "    x\n" * many + "  ...\n"
    output = _short("start", "run T", *["output T"] * many, "fail T", "fail")
    deep = "".join(f"{' ' * index}ok 1 a\n" for index in range(1500, -1, -1))
    start = time.perf_counter()
    for form, raw, state in (
        ("tap", f"1..1\nnot ok 1 - a\n{details}", "counted"),
        ("go-json", output, "counted"),
        ("tap", f"{deep}1..1\n", "counted"),
    ):
        assert_that(str(samples.text(form, raw).tests.state)).is_equal_to(state)
    assert_that(time.perf_counter() - start).is_less_than(10)


def test_bats_writes_a_dash_and_todo_as_part_of_the_title() -> None:
    """Only the caller can distinguish this BATS failure from a TAP TODO."""
    stream = (
        "1..3\nnot ok 1 - verify # TODO in 1ms\n"
        "ok 2 - other # TODO in 2ms\nok 3 later in 0ms # skip wait\n"
    )
    tests = samples.readers.read(
        samples.readers.Format.TAP,
        [("results.tap", stream.encode())],
        tool=measured.Tool(name="bats"),
    ).tests
    assert_that(tests.counts.failed).is_equal_to(1)
    assert_that(tests.counts.passed).is_equal_to(1)
    assert_that(tests.failed.tests[0].id).is_equal_to("- verify # TODO")
    assert_that(tests.skipped.tests[0].reason).is_equal_to("wait")
    assert_that(samples.text("tap", stream).tests.counts.expected_failures).is_equal_to(
        1
    )


@pytest.mark.parametrize("name", ["results.tap", "report.xml"])
def test_a_bats_failure_keeps_all_its_lines(name: str) -> None:
    """BATS puts what a command printed below the assertion that failed."""
    tests = samples.read(samples.RUNNERS / "bats/output" / name).tests.failed.tests
    assert_that([test.message for test in tests]).is_equal_to(
        [
            "  `assert_success' failed\n\n-- command failed --\nstatus : 1\n"
            "output : division by zero\n--",
            "  `false' failed\nfirst\n\n  third, indented",
        ]
    )


def test_a_long_bats_failure_is_cut_like_any_message() -> None:
    """The limit of a message is for all its lines together, and the entry says so."""
    raw = (samples.RUNNERS / "bats/output/results.tap").read_text("utf-8")
    long = raw.replace("division by zero", "x" * declare.LONG)
    test = samples.text("tap", long).tests.failed.tests[0]
    assert_that(test.message).is_length(declare.LONG)
    assert_that(test.cut).is_equal_to(("message",))
