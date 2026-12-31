# SPDX-License-Identifier: MIT
"""The reader of JUnit XML: totals, repeated names, what is no test (#2123)."""

from __future__ import annotations

from typing import Any

import pytest
import report_samples as samples
from assertpy import assert_that
from report import declare

OLD = samples.FIXTURES / "junit" / "reader"
FAIL = '<failure message="boom"/>'
UNREADABLE = declare.TestsState.UNREADABLE


def _case(name: str, inner: str = "", more: str = "") -> str:
    """Return a test case."""
    return f'<testcase classname="c" name="{name}" {more}>{inner}</testcase>'


def _read(*cases: str, exit_code: int | None = None, **totals: int) -> Any:
    """Read a made-up suite."""
    attrs = "".join(f' {key}="{value}"' for key, value in totals.items())
    body = "".join(cases)
    raw = f'<testsuite name="s"{attrs}>{body}</testsuite>'.encode()
    form = samples.readers.Format.JUNIT
    return samples.readers.read(form, [("made-up", raw)], exit_code=exit_code)


def _counts(got: Any) -> tuple[int, int, int, int | None]:
    """Return passed, failed, skipped and flaky."""
    counts = got.tests.counts
    return counts.passed, counts.failed, counts.skipped, counts.flaky


@pytest.mark.parametrize(
    ("exit_code", "others", "counts"),
    [
        (0, "", (0, 0, 0, 1)),
        (1, "", (1, 1, 0, None)),
        (None, "", (1, 1, 0, None)),
        (1, _case("b", FAIL), (0, 1, 0, 1)),
        (1, _case("b", FAIL) * 2, (0, 1, 0, 1)),
        (1, _case("", FAIL), (0, 0, 0, 1)),
        (None, _case("b", FAIL), (1, 2, 0, None)),
    ],
)
def test_an_equal_name_is_a_retry_only_when_the_run_confirms_it(
    exit_code: int | None, others: str, counts: tuple[int, ...]
) -> None:
    """Exit code 0, or another failure that explains it; else both count."""
    got = _read(_case("a", FAIL), _case("a"), others, exit_code=exit_code)
    assert_that(_counts(got)).is_equal_to(counts)
    kind = got.tests.flaky or got.tests.failed
    assert_that((kind.tests[0].name, kind.tests[0].message)).is_equal_to(("a", "boom"))
    assert_that(kind.tests[0].attempts).is_equal_to(2 if got.tests.flaky else None)


def test_two_real_tests_with_one_name_and_a_real_retry() -> None:
    """The two files have the same form; the exit code tells them apart."""
    two, retry = (
        samples.FOLDER / "vitest-same-name.xml",
        samples.RUNNERS / "go/flaky/junit.xml",
    )
    for path, exit_code, counts in (
        (two, 1, (1, 1, 0, None)),
        (two, None, (1, 1, 0, None)),
        (retry, 0, (1, 0, 0, 1)),
        (retry, None, (2, 1, 0, None)),
    ):
        got = samples.read(path, exit_code=exit_code)
        assert_that(_counts(got)).described_as(f"{exit_code}").is_equal_to(counts)


def test_a_failure_in_another_file_of_the_run_explains_the_exit_code() -> None:
    """Surefire and Gradle write one file per class; the run is all of them."""
    form = samples.readers.Format.JUNIT
    bodies = _case("a", FAIL) + _case("a"), _case("b", FAIL)
    files = [
        (f"{index}.xml", f"<testsuite>{body}</testsuite>".encode())
        for index, body in enumerate(bodies)
    ]
    got = samples.readers.read(form, files, exit_code=1)
    assert_that(_counts(got)).is_equal_to((0, 1, 0, 1))


def test_a_retry_that_the_file_marks_needs_no_exit_code() -> None:
    """Surefire, nextest, pytest and every JSON report say it themselves."""
    for name in (
        *("junit-maven/flaky/TEST-sample.FlakyTest.xml", "nextest/flaky/junit.xml"),
        *("pytest/flaky/junit.xml", "pytest/flaky/pytest-report.json"),
        *("jest/flaky/jest-report.json", "vitest/flaky/vitest-report.json"),
        *("playwright/flaky/playwright-report.json", "go/flaky/go-test.json"),
    ):
        for exit_code in (None, 1):
            got = samples.read(samples.RUNNERS / name, exit_code=exit_code)
            assert_that(got.tests.counts.flaky).described_as(name).is_equal_to(1)


def test_a_pass_and_then_a_failure_are_two_tests() -> None:
    """Nothing is retried after it passed: this is a second test with the name."""
    for exit_code in (0, 1, None):
        two = _read(_case("a"), _case("a", FAIL), exit_code=exit_code)
        assert_that(_counts(two)).is_equal_to((1, 1, 0, None))


def test_broken_set_ups_with_one_name_are_all_named() -> None:
    """BATS calls every broken ``setup_file`` the same; a file breaks once."""
    broken = _case("setup_file failed", FAIL)
    assert_that(_read(broken, broken, exit_code=1).tests.errors.number).is_equal_to(2)
    jest = samples.read(samples.FOLDER / "jest-suite-error.xml").tests.errors
    assert_that((jest.number, jest.counted)).is_equal_to((1, 0))
    assert_that(jest.tests[0].message).starts_with("    Must use import to load ES")


def test_two_passed_tests_with_one_name_are_not_flaky() -> None:
    """Unless the suite counts them as one, as pytest does for a retry."""
    assert_that(_counts(_read(_case("a"), _case("a"), tests=2))).is_equal_to(
        (2, 0, 0, None)
    )
    assert_that(_counts(_read(_case("a"), _case("a"), tests=1))).is_equal_to(
        (0, 0, 0, 1)
    )


def test_the_line_tells_two_tests_with_one_name_apart() -> None:
    """bun gives the line; a failed test is then not hidden by the next one."""
    first, second = _case("a", FAIL, 'line="1"'), _case("a", "", 'line="2"')
    got = _read(first, second, exit_code=0, tests=2)
    assert_that(_counts(got)).is_equal_to((1, 1, 0, None))


def test_equal_names_in_two_suites_are_two_tests() -> None:
    """A retry is always written into the same suite."""
    suites = "".join(
        f'<testsuite name="s{index}" tests="1">{case}</testsuite>'
        for index, case in enumerate((_case("a", FAIL), _case("a")))
    )
    raw = f'<testsuites tests="2">{suites}</testsuites>'.encode()
    form = samples.readers.Format.JUNIT
    got = samples.readers.read(form, [("made-up", raw)], exit_code=0)
    assert_that(_counts(got)).is_equal_to((1, 1, 0, None))


def test_attempts_inside_a_test_case() -> None:
    """Surefire and nextest write earlier attempts into the last one."""
    flaky = '<flakyFailure message="first"><stackTrace>x</stackTrace></flakyFailure>'
    again = f"{FAIL}<rerunFailure/><rerunFailure/>"
    got = _read(_case("a", flaky), _case("b", again), tests=2, failures=1)
    assert_that(_counts(got)).is_equal_to((0, 1, 0, 1))
    assert_that(got.tests.flaky.tests[0].message).is_equal_to("first")
    assert_that(got.tests.failed.tests[0].attempts).is_equal_to(3)


def test_output_captured_in_an_attempt_is_not_its_message() -> None:
    """nextest puts the output of an attempt inside the attempt."""
    inner = "<flakyFailure>said<system-out>printed<b/></system-out></flakyFailure>"
    test = _read(_case("a", inner), tests=1).tests.flaky.tests[0]
    assert_that(test.message).is_equal_to("said")


@pytest.mark.parametrize(
    ("name", "counts"),
    [
        ("double-fail.xml", (1, 1, 0, None)),
        ("double-fail-merged.xml", (1, 1, 0, None)),
        ("googletest-two-failures.xml", (1, 1, 0, None)),
        ("nested-suites.xml", (1, 1, 1, None)),
        ("pytest-teardown-xfail.xml", (0, 0, 0, None)),
        ("case-outside-suite.xml", (1, 0, 0, None)),
        ("repeated-passes.xml", (3, 0, 0, None)),
        ("repeated-failures.xml", (1, 1, 0, None)),
    ],
)
def test_the_files_of_todays_reader(name: str, counts: tuple[int, ...]) -> None:
    """Its known files are read; repeated failures are attempts of one test now."""
    assert_that(_counts(samples.read(OLD / name))).is_equal_to(counts)


def test_a_tear_down_error_is_beside_the_failed_test() -> None:
    """It counts as a test only when the suite counts it."""
    for name, counted in (("double-fail.xml", 1), ("double-fail-merged.xml", 0)):
        errors = samples.read(OLD / name).tests.errors
        assert_that((errors.number, errors.counted)).is_equal_to((1, counted))


def test_skipped_tests_that_are_only_counted_have_no_name() -> None:
    """Mocha's reporter leaves them out, jest-junit writes a todo like a pass."""
    mocha = samples.read(samples.FOLDER / "mocha.xml").tests
    assert_that((len(mocha.skipped.tests), mocha.skipped.omitted)).is_equal_to((0, 2))
    jest = samples.read(samples.RUNNERS / "jest/failed/junit.xml").tests
    assert_that((len(jest.skipped.tests), jest.skipped.omitted)).is_equal_to((1, 1))


@pytest.mark.parametrize(
    "case",
    [
        '<testcase classname="" name="t.m"><error message="collection failure"/>',
        '<testcase classname="t" name="a"><error message="failed on setup with x"/>',
        '<testcase classname="A" name=""><error message="no set-up"/>',
        '<testcase classname="A" name="initializationError"><failure/>',
        '<testcase classname="" name="setUpClass (t.A)"><error/>',
        '<testcase classname="a/b.js" name="a/b.js"><failure/>',
        '<testcase classname="x" name="b.js" file="/w/a/b.js"><failure/>',
        '<testcase classname="g" name="g &quot;after each&quot; hook"><failure/>',
    ],
)
def test_what_is_no_test_is_an_error_outside_one(case: str) -> None:
    """The file says so itself, in the words and forms of real tools."""
    suite = f'<testsuite name="a/b.js" tests="1">{case}</testcase></testsuite>'
    tests = samples.text("junit", suite).tests
    assert_that(tests.counts.total).is_zero()
    assert_that((tests.errors.number, tests.errors.counted)).is_equal_to((1, 1))


def test_an_exception_in_a_test_is_a_failed_test() -> None:
    """Surefire, unittest and PHPUnit write it as ``<error>``."""
    got = _read(_case("a", '<error message="boom"/>'), tests=1, errors=1)
    assert_that(_counts(got)).is_equal_to((0, 1, 0, None))
    assert_that(got.tests.errors).is_none()


def test_declared_failures_keep_their_reason() -> None:
    """pytest, unittest and node:test each have their own mark."""
    got = _read(
        _case("a", '<skipped type="pytest.xfail" message="bug 1"/>'),
        _case("b", '<skipped type="XFAIL" message="expected failure: x"/>'),
        _case("c", f'<skipped type="todo" message="later"/>{FAIL}'),
        _case("d", '<skipped type="todo" message="true"/>'),
        tests=4,
    ).tests
    said = [(test.reason, test.message) for test in got.expected_failures.tests]
    assert_that(said).is_equal_to(
        [("bug 1", None), (None, "expected failure: x"), ("later", "boom")]
    )
    assert_that(got.skipped.tests[0].reason).is_equal_to("todo")


def test_messages_keep_their_line_breaks() -> None:
    """XML makes a space of a line break in an attribute; the text has it."""
    rspec = samples.read(samples.FOLDER / "rspec.xml").tests.failed.tests
    assert_that(rspec[0].message).is_equal_to(
        "  expected: 5\n       got: 4\n\n  (compared using ==)"
    )
    vitest = samples.read(samples.FOLDER / "vitest.xml").tests.failed.tests
    assert_that(vitest[-1].message).is_equal_to("Error: always\nmore")
    php = samples.read(samples.FOLDER / "phpunit.xml").tests.failed.tests
    assert_that(php[0].message).is_equal_to(
        "Failed asserting that 4 is identical to 5."
    )


def test_ids_name_class_and_test_once() -> None:
    """The same id as today's reader, unless the name says the class already."""
    ids = {
        name: samples.read(samples.FOLDER / name).tests.failed.tests[0].id
        for name in ("mocha.xml", "dotnet.xml", "gotestsum.xml")
    }
    assert_that(ids).is_equal_to(
        {
            "mocha.xml": "calc adds wrongly",
            "dotnet.xml": "Sample.CalcTests::Data(v: 2)",
            "gotestsum.xml": "example.com/calc::TestTable/two_words",
        }
    )


def test_time_and_runtime_are_the_files_own() -> None:
    """A local time without a zone is unknown, and so is a time no suite has."""
    go = samples.read(samples.RUNNERS / "go/flaky/junit.xml")
    assert_that((go.runtime.name, go.runtime.version)).is_equal_to(
        ("Go", "go1.27.4 linux/arm64")
    )
    assert_that(go.timing.started).is_equal_to("2026-12-30T07:48:09Z")
    assert_that((go.timing.duration_ms, go.timing.reported)).is_equal_to(
        (127, "0.126664")
    )
    node = samples.read(samples.RUNNERS / "node-test/failed/junit.xml").timing
    assert_that((node.duration_ms, node.started)).is_equal_to((50, None))
    bats = samples.read(samples.RUNNERS / "bats/failed/report.xml").timing
    assert_that(bats.started).is_none()
    assert_that(samples.read(samples.FOLDER / "unittest.xml").timing).is_none()


def test_flakes_total_of_surefire_is_a_check() -> None:
    """Surefire counts flaky tests itself; without any the count is 0."""
    path = samples.RUNNERS / "junit-maven/failed/TEST-sample.MixedTest.xml"
    text = path.read_text("utf-8")
    assert_that(samples.read(path).tests.counts.flaky).is_zero()
    wrong = samples.text("junit", text.replace('flakes="0"', 'flakes="1"')).tests
    assert_that(wrong.reason).contains("flakes=1 but the report holds 0")


def test_a_file_that_is_not_all_there_is_refused_by_name() -> None:
    """The reason names the file, and a known cause of the difference."""
    tests = samples.read(OLD / "pytest-teardown-skip.xml").tests
    assert_that(tests.state).is_equal_to(declare.TestsState.UNREADABLE)
    assert_that(tests.reason).starts_with("pytest-teardown-skip.xml: tests=2")
    assert_that(tests.reason).contains("a pytest.skip() raised in fixture teardown")


def test_a_skip_after_a_rerun_keeps_its_reason() -> None:
    """The last attempt is the end of the test, with all it says."""
    skip = '<skipped type="pytest.skip" message="no database"/>'
    totals = {"tests": 1, "failures": 0, "errors": 0, "skipped": 1}
    test = _read(_case("a"), _case("a", skip), **totals).tests.skipped.tests[0]
    assert_that((test.reason, test.attempts)).is_equal_to(("no database", 2))


def test_a_name_is_kept_as_the_tool_wrote_it() -> None:
    """Two tests can differ by a space alone; without it they would be one."""
    found = []
    for name in ("foo", "foo ", " foo"):
        case = f'<testcase classname=" c" name="{name}"><failure message="boom"/>'
        text = f'<testsuite tests="1" failures="1">{case}</testcase></testsuite>'
        read = samples.readers.read(
            samples.readers.Format.JUNIT, [("a.xml", text.encode())], exit_code=1
        )
        found += [(test.id, test.name) for test in read.tests.failed.tests]
    assert_that(found).is_equal_to(
        [(" c::foo", "foo"), (" c::foo ", "foo "), (" c:: foo", " foo")]
    )
