# SPDX-License-Identifier: MIT
"""Each reader takes out the stack of its own tool, and of no other (#2123)."""

from __future__ import annotations

import json
from pathlib import Path
from textwrap import dedent
from typing import Any
from xml.sax.saxutils import escape, quoteattr

import pytest
import report_build as sample
import report_samples as samples
from assertpy import assert_that
from report import merge
from report.readers import forms, junit_tool, junit_tree, messages

JAVASCRIPT = (
    "    at f (/a.js:1:2)\n    at new Promise (<anonymous>)\n    at /b.js:3:4\n"
    "    at async g (/my project/a (b)/c.ts:5:6)\n"
    "    at async Promise.all (index 0)\n"
)
EXCERPT = "    5 | f();\n  > 6 |   g();\n      |   ^\n    7 | h();\n"
STACKS = {
    "javascript": JAVASCRIPT + EXCERPT,
    "vitest": " ❯ f /a.test.js:1:2\n ❯ my project/b.js:3:4\n",
    "playwright": (
        "    Error Context: ../a/error-context.md\n"
        "    attachment #2: trace (application/zip) ─────────\n    a/trace.zip\n"
        "    Usage:\n\n        npx playwright show-trace a/trace.zip\n\n    ─────────\n"
    ),
    "java": (
        "\tat a.B.c(B.java:3)\n\tat java.base/d.E.f(Unknown Source)\n"
        "\tat a.B.adds two numbers(B.kt:7)\n"
    ),
    "dotnet": "   at A.B(Int32 c) in /src/B.cs:line 3\n",
    "go": (
        "goroutine 7 [running]:\nmain.f(0x1)\n\t/a.go:3 +0x1d\nmain.main()\n\t/a.go:9\n"
    ),
    "rust": (
        "stack backtrace:\n   0: begin_panic\n             at /rustc/std.rs:5:1\n"
        "   1: calc::f\n             at ./src/lib.rs:3:5\n"
        "note: Some details are omitted, run with `RUST_BACKTRACE=full` for a verbose "
        "backtrace.\n"
    ),
    "python": (
        'Traceback (most recent call last):\n  File "/a.py", line 3, in f\n    g()\n'
        '    ~^^\n  File "/a.py", line 5, in g\n    raise E\n'
    ),
}


def _suites(**attrs: str) -> str:
    """Return the root of a JUnit file with its attributes."""
    return "<testsuites " + " ".join(f"{k}={quoteattr(v)}" for k, v in attrs.items())


def _junit(text: str, root: str, inside: str = "", kind: str = "failure") -> Any:
    """Read a JUnit file with one failure that has no attribute for the message."""
    return samples.text(
        "junit",
        f'{root}><testsuite name="s" tests="1" failures="1">{inside}<testcase '
        f'classname="c" name="t"><failure type="{kind}">{escape(text)}</failure>'
        "</testcase></testsuite></testsuites>",
    )


def _jest(text: str) -> Any:
    """Read a JSON report of Jest or Vitest."""
    test = {"status": "failed", "title": "t", "failureMessages": [text]}
    file = {"name": "a.js", "status": "failed", "assertionResults": [test]}
    return samples.text("jest-json", {"numTotalTests": 1, "testResults": [file]})


def _go(text: str) -> Any:
    """Read the events of ``go test -json``."""
    events: list[dict[str, str]] = [
        {"Action": "run", "Test": "T"},
        {"Action": "output", "Test": "T", "Output": "=== RUN   T\n"},
        *(
            {"Action": "output", "Test": "T", "Output": line}
            for line in text.splitlines(keepends=True)
        ),
        {"Action": "fail", "Test": "T"},
        {"Action": "fail"},
    ]
    lines = [json.dumps({**one, "Package": "p"}) for one in events]
    return samples.text("go-json", "\n".join(lines))


GO_VERSION = '<properties><property name="go.version" value="go1"/></properties>'
MAVEN = "https://example.org/surefire-test-report.xsd"
#: How a text gets into the report of each tool, and the stacks that are its own.
READERS: dict[str, tuple[Any, tuple[str, ...]]] = {
    "Jest, JSON": (_jest, ("javascript",)),
    "go test -json": (_go, ("go",)),
    "Jest": (lambda t: _junit(t, _suites(name="jest tests")), ("javascript",)),
    "Vitest": (
        lambda t: _junit(t, _suites(name="vitest tests")),
        ("javascript", "vitest"),
    ),
    "Bun": (lambda t: _junit(t, _suites(name="bun test")), ("javascript",)),
    "Playwright": (
        lambda t: _junit(f"\n  c:7:1 › t ─────────\n\n{t}", _suites(id="")),
        ("javascript", "playwright"),
    ),
    "nextest": (lambda t: _junit(t, _suites(name="nextest-run")), ("rust",)),
    "pytest": (lambda t: _junit(t, _suites(name="pytest tests")), ("python",)),
    "gotestsum": (lambda t: _junit(t, _suites(), GO_VERSION), ("go",)),
    "Maven": (lambda t: _junit(t, _suites(schema=MAVEN)), ("java",)),
    "an unknown tool": (lambda t: _junit(t, _suites(name="my tests")), ()),
}


@pytest.mark.parametrize("stack", STACKS)
@pytest.mark.parametrize("tool", READERS)
def test_a_tool_loses_its_own_stack_and_no_other(tool: str, stack: str) -> None:
    """What looks like the stack of another tool is a part of the message."""
    read, own = READERS[tool]
    text = f"boom\n{STACKS[stack]}Caused by: bang\n{STACKS[stack]}at 09:00"
    wanted = "boom\nCaused by: bang\nat 09:00" if stack in own else text
    (test,) = read(text).tests.failed.tests
    assert_that(test.message).is_equal_to(wanted)
    assert_that(test.cut).is_empty()


@pytest.mark.parametrize(
    "text",
    [
        "at least 3 (of 5) were expected",
        "  at 5 o'clock\n  at noon (local time)",
        "wrong table:\n | a | b |\n | 1 | 2 |",
        "list:\n  1 | one\n  2 | two",
        "● is a bullet, not a title",
        "Traceback (most recent call last): was not expected",
        "Traceback (most recent call last):\n  a line of the log\nend",
        "the shop is closed\nat 09:00\nexpected: open",
        "at 09:00:15\nexpected: open",
        "at 12/31/2026 09:00:00\nexpected: open",
        "closed at\n  at noon (09:00:15)\nexpected: open",
        "closed at\n  at noon (12/31/2026 09:00:15)\nexpected: open",
        "at api.example.com:443\nexpected: open",
        "at api/orders:3:4\nexpected: open",
        "calls:\n  at api.get(/a.js:1)\nexpected: 4",
        "❯ 09:00:15\nexpected: open",
        "calls:\n  at most(3)\nexpected: 4",
        "goroutine 7 [running]:\nwas not expected",
        "stack backtrace:\nwas not expected",
        "note: run with `RUST_BACKTRACE=1` or without",
        "   > 1 | one\n     2 | two\nexpected: 3",
        "problem\nError Context: docs.md\nactual: 42",
        "Error Context: none\nRetry #1 was not expected",
    ],
)
def test_a_text_that_only_looks_like_a_stack_stays(text: str) -> None:
    """Nothing of a message may be lost for a likeness, whatever the tool is."""
    tools = [one for one in vars(forms).values() if isinstance(one, forms.Forms)]
    assert_that(len(tools)).is_greater_than(10)
    for tool in tools:
        assert_that(forms.without_stack(text, tool)).is_equal_to(text)


def test_only_php_and_ruby_end_with_the_place_alone() -> None:
    """PHPUnit and RSpec write it below the message; elsewhere it is a value."""
    text = "no such file:\n\n/etc/hosts:3"
    assert_that(forms.without_stack(text, forms.PLACES)).is_equal_to("no such file:")
    assert_that(forms.without_stack(text, forms.UNKNOWN)).is_equal_to(text)
    assert_that(forms.without_stack("/a.php:3", forms.PLACES)).is_equal_to("/a.php:3")


@pytest.mark.parametrize("second", ["boom 1", "boom 2"])
def test_a_retry_is_shown_when_it_says_something_else(second: str) -> None:
    """Playwright writes all attempts of a failed test into one text."""
    text = (
        f"    Error: boom 1\n\n{EXCERPT}"
        f"        at /a.spec.js:8:3\n\n    Retry #1 ─────\n\n    Error: {second}\n\n"
        f"{EXCERPT}        at /a.spec.js:8:3\n"
    )
    kept = forms.without_stack(text, forms.PLAYWRIGHT)
    more = "\n\n\n    Retry #1 ─────\n\n    Error: boom 2" if second == "boom 2" else ""
    assert_that(kept).is_equal_to(f"    Error: boom 1{more}")


def test_two_failures_of_two_jobs_stay_two() -> None:
    """The lines that differ look like the forms of another tool."""
    root = _suites(name="nextest-run")
    for one, other in (
        ("problem\nError Context: docs.md\nactual: 42", "actual: 53"),
        ("no answer\nat api.example.com:443", "at api.example.com:8443"),
    ):
        texts = one, one.rpartition("\n")[0] + "\n" + other
        jobs = []
        for number, text in enumerate(texts, 1):
            tests = _junit(text, root).tests
            jobs.append(sample.leg(str(number), ("1", "2"), tests))
        found = merge.joined(jobs)
        assert_that([item.test.message for item in found]).is_equal_to([*texts])


def test_a_cause_below_the_first_frames_is_kept() -> None:
    """Maven's attribute has the first line only; the body goes on below the stack."""
    path = samples.RUNNERS / "junit-maven/failed/TEST-sample.MixedTest.xml"
    raw = path.read_text("utf-8")
    end = "]]></error>"
    cause = "Caused by: java.io.IOException: connection reset"
    assert_that(raw).contains(end)
    changed = raw.replace(end, f"{cause}\n\tat sample.Calc.read(Calc.java:9)\n{end}", 1)
    test = samples.text("junit", changed).tests.failed.tests[0]
    assert_that(test.message).is_equal_to(
        f"java.lang.ArithmeticException: division by zero\n{cause}"
    )


@pytest.mark.parametrize("name", ["runners/jest/failed", "runners/vitest/failed"])
def test_a_folder_with_a_space_is_a_place_too(name: str) -> None:
    """The brackets say where the path ends."""
    tool = name.split("/")[1]
    stack = "".join(
        f"    at f{n} (/my project/a.test.js:{n}:2)\n" for n in range(1, 43)
    )
    path = samples.FIXTURES / name / f"{tool}-report.json"
    data = json.loads(path.read_text("utf-8"))
    for file in data["testResults"]:
        for test in file["assertionResults"]:
            if test["failureMessages"]:
                text = f"Error: boom\n{stack}Caused by: no server"
                test["failureMessages"] = [text]
    (test,) = samples.text("jest-json", data).tests.failed.tests
    assert_that(test.message).is_equal_to("Error: boom\nCaused by: no server")
    assert_that(test.cut).is_empty()


def test_the_dots_pytest_adds_are_not_the_message() -> None:
    """It cuts the first line and names the lines it left out."""
    line = "x" * 620
    body = f"E       ValueError: {line}\nE       expected: open\nE       actual: closed"
    note = "\n[+2 more lines; full report in element text]"
    short = f"ValueError: {line[:488]}...{note}"
    full = f"ValueError: {line}\nexpected: open\nactual: closed"
    assert_that(messages.unshortened(short, body)).is_equal_to((full, False))
    # Dots of the message itself count first.
    dots = "E   a...\nE   b\n\nE   c"
    assert_that(messages.unshortened(f"a...{note}", dots)[0]).starts_with("a...\nb")


def test_the_callers_name_of_a_tool_counts_when_the_file_has_none() -> None:
    """jest-junit lets the project name the run."""
    file = junit_tree.Suite({"name": "my tests"})
    assert_that(junit_tool.forms_of_file(file, "Jest")).is_equal_to(forms.JEST)
    assert_that(junit_tool.forms_of_file(file, "ours")).is_equal_to(forms.UNKNOWN)
    named = junit_tree.Suite({"name": "nextest-run"})
    assert_that(junit_tool.forms_of_file(named, "Jest")).is_equal_to(forms.RUST)


def _kinds(name: str) -> set[int]:
    """Return which forms the failures of a recorded file get, by their identity."""
    tree = junit_tree.parse((samples.FIXTURES / name).read_bytes())
    found = set()

    def look(suite: Any, around: forms.Forms) -> None:
        """Go through a suite as the reader does."""
        for case in suite.cases:
            for result in case.of("failure", "error"):
                found.add(id(junit_tool.forms_of(result, around, case)))
        for inner in suite.suites:
            look(inner, junit_tool.forms_of_suite(inner, around))

    look(tree, junit_tool.forms_of_file(tree))
    return found


MARKED = {
    "report-readers/samples/dotnet.xml": forms.DOTNET,
    "report-readers/samples/gotestsum.xml": forms.GO,
    "report-readers/samples/gradle-retry.xml": forms.JAVA,
    "report-readers/samples/mocha.xml": forms.JAVASCRIPT,
    "report-readers/samples/node-nested.xml": forms.NODE,
    "report-readers/samples/node.xml": forms.NODE,
    "report-readers/samples/phpunit.xml": forms.PLACES,
    "report-readers/samples/rspec.xml": forms.PLACES,
    "runners/bats/failed/report.xml": forms.BATS,
    "runners/bun-test/failed/junit.xml": forms.JAVASCRIPT,
    "runners/go/failed/junit.xml": forms.GO,
    "runners/jest/failed/junit.xml": forms.JEST,
    "runners/junit-maven/failed/TEST-sample.MixedTest.xml": forms.JAVA,
    "runners/nextest/failed/junit.xml": forms.RUST,
    "runners/node-test/failed/junit.xml": forms.NODE,
    "runners/node-test/message/junit.xml": forms.NODE,
    "runners/playwright/failed/junit.xml": forms.PLAYWRIGHT,
    "runners/playwright/messages/junit.xml": forms.PLAYWRIGHT,
    "runners/pytest/failed/junit.xml": forms.PYTHON,
    "runners/swift-testing/failed/junit-swift-testing.xml": forms.UNKNOWN,
    "runners/vitest/failed/junit.xml": forms.VITEST,
}


@pytest.mark.parametrize("name", MARKED)
def test_a_recorded_file_is_known_by_its_own_mark(name: str) -> None:
    """No caller has to name the tool of a file that names it."""
    assert_that(_kinds(name)).is_equal_to({id(MARKED[name])})


@pytest.mark.parametrize("name", ["junit.xml", "playwright-report.json"])
def test_playwright_keeps_causes_and_values(name: str) -> None:
    """Its title has a space in the path, and one is too long for the rule behind it."""
    path = samples.RUNNERS / "playwright/messages" / name
    causes, *values = samples.read(path).tests.failed.tests
    assert_that(dedent(causes.message)).is_equal_to(
        "Error: could not load\n\n"
        "[cause]: Error: missing key\n[cause]: Error: empty file"
    )
    assert_that([dedent(test.message) for test in values]).is_equal_to(
        [
            "Error: expect(received).toBe(expected) // Object.is equality\n\n"
            f"Expected: 200\nReceived: {status}"
            for status in (403, 404)
        ]
    )


SOFT = "Error: expect(received).toBe(expected) // Object.is equality\n\n"


@pytest.mark.parametrize("name", ["junit.xml", "playwright-report.json"])
def test_playwright_with_the_project_in_every_name(name: str) -> None:
    """The case has the project before the name, the title before the file."""
    path = samples.RUNNERS / "playwright/named" / name
    causes, *values, soft = samples.read(path).tests.failed.tests
    assert_that(causes.message).contains("[cause]: Error: missing key")
    for test, status in zip(values, (403, 404), strict=True):
        assert_that(test.message).contains(f"Received: {status}")
    # Two soft failures of one attempt; a title of its own can begin with a bracket.
    lines = [line.strip() for line in soft.message.splitlines() if line.strip()]
    assert_that("\n".join(lines)).is_equal_to(
        f"{SOFT}Expected: 200\nReceived: 403\n{SOFT}"
        'Expected: "granted"\nReceived: "denied"'.replace("\n\n", "\n")
    )
    assert_that(soft.cut).is_empty()


def test_a_title_can_begin_like_the_project(tmp_path: Path) -> None:
    """Without ``includeProjectInTestName`` the brackets are a part of the title."""
    name = "[desktop chrome] an unknown visitor"
    place = f'name={quoteattr(name)} classname="a.spec.js" time="1"'
    path = tmp_path / "junit.xml"
    path.write_text(
        '<testsuites tests="1" failures="1" skipped="0" errors="0" time="1">'
        '<testsuite name="a.spec.js" tests="1" failures="1" skipped="0" errors="0">'
        f'<testcase {place}><failure message="not equal" type="Error">'
        f"<![CDATA[  [desktop chrome] › a.spec.js:3:1 › {name} ────\n\n"
        "    Error: not equal\n\n    Expected: 200\n    Received: 403\n"
        "]]></failure></testcase></testsuite></testsuites>",
        "utf-8",
    )
    (test,) = samples.read(path).tests.failed.tests
    assert_that(dedent(test.message)).is_equal_to(
        "Error: not equal\n\nExpected: 200\nReceived: 403"
    )


@pytest.mark.parametrize("name", ["junit.xml", "vitest-report.json"])
def test_vitest_shows_every_failure_of_a_test(name: str) -> None:
    """Soft assertions of one attempt, and attempts that failed in another way."""
    path = samples.RUNNERS / "vitest/soft" / name
    soft, again = samples.read(path).tests.failed.tests
    assert_that(soft.message).contains("expected 403 to be 200", "expected 'denied'")
    assert_that(again.message).contains("expected 1 to be +0", "expected 2 to be +0")
    assert_that(soft.message + again.message).does_not_contain("soft.test.js")


def test_all_failures_together_have_one_limit() -> None:
    """What does not fit is cut, and the entry says so."""
    path = samples.RUNNERS / "vitest/soft/vitest-report.json"
    data = json.loads(path.read_text("utf-8"))
    test = data["testResults"][0]["assertionResults"][0]
    test["failureMessages"] = ["Error: " + letter * 1500 for letter in "ab"]
    found = samples.text("jest-json", data).tests.failed.tests[0]
    assert_that(found.message).is_length(2000).contains("a" * 1500 + "\n\nError: bbb")
    assert_that(found.cut).is_equal_to(("message",))
    test["failureMessages"] = ["Error: boom\n    at /a.js:1:2"] * 3
    found = samples.text("jest-json", data).tests.failed.tests[0]
    assert_that(found.message).is_equal_to("Error: boom")


@pytest.mark.parametrize("root", ["bun test", "my tests"])
def test_a_line_that_begins_like_go_stays(root: str) -> None:
    """Only a file that says it is Go, or a whole output of a Go test, is read so."""
    text = "check failed\n=== RUNNING GET ===\n--- FAIL: upload\ninvalid response"
    (test,) = _junit(text, _suites(name=root)).tests.failed.tests
    assert_that(test.message).is_equal_to(text)
    skipped = (
        '<testsuite name="s" tests="1" skipped="1"><testcase classname="c" name="t">'
        '<skipped message="=== RUN of the day&#10;    a.go:3: later"/></testcase>'
        "</testsuite>"
    )
    (one,) = samples.text("junit", skipped).tests.skipped.tests
    assert_that(one.reason).is_equal_to("=== RUN of the day\n    a.go:3: later")


def test_what_a_go_test_logs_stays_too() -> None:
    """In Go's own output only the lines of the tool go."""
    text = "=== RUNNING GET ===\n--- FAIL: upload\nno answer"
    (test,) = _go(text).tests.failed.tests
    assert_that(test.message).is_equal_to(text)
    whole = f"=== RUN   T\n{text}\n--- FAIL: T (0.00s)\n"
    (test,) = _junit(whole, _suites(name="my tests")).tests.failed.tests
    assert_that(test.message).is_equal_to(text)


@pytest.mark.parametrize("turned", [False, True], ids=["Ruby first", "Ruby last"])
def test_the_mark_of_a_suite_is_for_that_suite(turned: bool) -> None:
    """A file joined from several tools has a suite of each."""
    ruby, other = (
        f'<testsuite name="{name}" tests="1" failures="1"><testcase classname="{name}" '
        f'name="t"><failure>{text}</failure></testcase></testsuite>'
        for name, text in (
            ("rspec", "expected: 5\n\n./a_spec.rb:3"),
            ("config", "invalid configuration at\n/etc/service.conf:22"),
        )
    )
    suites = [other, ruby] if turned else [ruby, other]
    file = f"<testsuites>{''.join(suites)}</testsuites>"
    tests = samples.text("junit", file).tests.failed.tests
    said = {test.suite: test.message for test in tests}
    assert_that(said).is_equal_to(
        {
            "rspec": "expected: 5",
            "config": "invalid configuration at\n/etc/service.conf:22",
        }
    )
