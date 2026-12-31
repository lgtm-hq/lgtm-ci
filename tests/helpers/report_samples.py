# SPDX-License-Identifier: MIT
"""The real result files for the readers of test reports, and their truth (#2123).

``SAMPLES`` is written by hand from what each tool printed about the run, quoted
in ``said``. Never fill it in from the readers: they are what it checks.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import Any

import report_build

readers: Any = import_module("report.readers")

FIXTURES = report_build.ROOT / "tests" / "fixtures"
FOLDER = FIXTURES / "report-readers" / "samples"
RUNNERS = FIXTURES / "runners"
NO_RESULTS = {"run.json", "expected.json", "runner.json", "package.json"}
COVERAGE = ("coverage", "jacoco", "cobertura")


@dataclass(frozen=True)
class Truth:
    """What a tool said about one run."""

    said: str
    #: Tests by their end; what is not named did not happen.
    counts: dict[str, int]
    #: Errors outside a test, and how many of them the file counts as tests.
    outside: tuple[int, int]
    #: Name and line of every failed test, in the order of the file.
    named: tuple[tuple[str, int | None], ...]


def truth(
    said: str,
    *,
    errors: int = 0,
    counted: int = 0,
    named: tuple[tuple[str, int | None], ...] = (),
    **counts: int,
) -> Truth:
    """Return the truth of one sample."""
    return Truth(said=said, counts=counts, outside=(errors, counted), named=named)


MOCHA = "2 passing, 2 pending, 2 failing: 'adds wrongly' and a before-all hook"
GRADLE = "8 tests completed, 5 failed, 1 skipped, over two attempts"
CALC = ("calc adds", "calc declared to fail, passes", "never")
SAMPLES = {
    "bats.tap": truth(
        said="1..6; not ok 2, 5 and 'setup_file failed'; ok 4 # skip",
        passed=2,
        failed=2,
        skipped=1,
        errors=1,
        counted=1,
        named=(("in a helper", 4), ("prints", 11)),
    ),
    "bats.xml": truth(
        said="as bats.tap",
        passed=2,
        failed=2,
        skipped=1,
        errors=1,
        counted=1,
        named=(("in a helper", 4), ("prints", 11)),
    ),
    "bun.xml": truth(
        said="4 pass, 1 skip, 1 todo, 3 fail, 1 error; the third is a file that "
        "did not load, which bun leaves out of the XML file",
        passed=4,
        failed=2,
        skipped=2,
        named=(("adds", 4), ("declared to fail, passes", 8)),
    ),
    "dotnet.xml": truth(
        said="Failed: 3, Passed: 2, Skipped: 1, Total: 6",
        passed=2,
        failed=3,
        skipped=1,
        named=(("Data(v: 2)", 9), ("Raises", 7), ("AddsWrongly", 6)),
    ),
    "go-packages.json": truth(
        said="FAIL calc: TestTable, TestTable/two_words; FAIL panics: TestPanics; "
        "FAIL bad: main boom; FAIL broken [build failed]",
        passed=3,
        failed=3,
        skipped=1,
        errors=2,
        named=(("TestTable", None), ("TestTable/two_words", 9), ("TestPanics", 4)),
    ),
    "gotestsum.xml": truth(
        said="as go-packages.json, from the same events",
        passed=3,
        failed=3,
        skipped=1,
        errors=2,
        named=(("TestTable/two_words", 9), ("TestTable", None), ("TestPanics", 4)),
    ),
    "go-count.json": truth(
        said="-count=2: TestTable and TestTable/two_words FAIL both times",
        passed=2,
        failed=2,
        skipped=1,
        named=(("TestTable", None), ("TestTable/two_words", 9)),
    ),
    "gradle-retry.xml": truth(
        said=f"{GRADLE}; secondTry() FAILED once, addsWrongly() twice",
        passed=1,
        failed=1,
        skipped=1,
        flaky=1,
        named=(("addsWrongly()", 9),),
    ),
    "gradle-broken.xml": truth(
        said=f"{GRADLE}; BrokenTest > initializationError FAILED, twice",
        errors=2,
        counted=2,
    ),
    "jest.json": truth(
        said="5 failed, 1 skipped, 1 todo, 5 passed, 12 total; one of the passed "
        "is test.failing, one took a retry; a suite failed to run",
        passed=3,
        failed=5,
        skipped=2,
        flaky=1,
        expected_failures=1,
        errors=1,
        named=(("one", 1), ("two", 1), ("adds", 3), (CALC[1][5:], 7), ("never", 13)),
    ),
    "jest-hooks.json": truth(
        said="Test Suites: 2 failed, 1 skipped, 1 passed; Tests: 1 failed, "
        "1 skipped, 4 passed, 6 total; afterAll broke in both failed files",
        passed=4,
        failed=1,
        skipped=1,
        errors=2,
        named=(("b", 1),),
    ),
    "jest-threshold.json": truth(
        said="Tests: 1 passed, 1 total; coverage threshold for lines (100%) not met",
        passed=1,
    ),
    "vitest-names.json": truth(said="Tests 3 passed (3)", passed=3),
    "jest.xml": truth(
        said="as jest.json; jest-junit writes neither the retry, nor test.failing, "
        "nor (by default) the suite that failed to run",
        passed=5,
        failed=5,
        skipped=2,
        named=(
            *(("hooked one", 1), ("hooked two", 1), (CALC[0], 3)),
            *((CALC[1], 7), (" never", 13)),
        ),
    ),
    "mocha.tap": truth(
        said=MOCHA,
        passed=2,
        failed=1,
        skipped=2,
        errors=1,
        counted=1,
        named=(("calc adds wrongly", None),),
    ),
    "mocha.xml": truth(
        said=MOCHA,
        passed=2,
        failed=1,
        skipped=2,
        errors=1,
        counted=1,
        named=(("calc adds wrongly", 4),),
    ),
    "mocha-xunit.xml": truth(
        said=MOCHA,
        passed=2,
        failed=1,
        skipped=2,
        errors=1,
        named=(("adds wrongly", 4),),
    ),
    "node.tap": truth(
        said="tests 9, pass 2, fail 4, cancelled 1, skipped 1, todo 1; the todo ran "
        "and failed; one of the failed is a file that did not load",
        passed=2,
        failed=4,
        skipped=1,
        expected_failures=1,
        errors=2,
        counted=1,
        named=(("adds wrongly", 5), ("child", 10), ("parent", 10), ("one", 2)),
    ),
    "node.xml": truth(
        said="as node.tap; the XML file has no test that has tests in it (parent), "
        "and does not say that the hook of a suite failed",
        passed=2,
        failed=3,
        skipped=1,
        expected_failures=1,
        errors=1,
        counted=1,
        named=(("adds wrongly", 5), ("child", 10), ("one", None)),
    ),
    "node-nested.tap": truth(
        said="tests 5, pass 2, fail 2, skipped 1",
        passed=2,
        failed=2,
        skipped=1,
        named=(("two", 6), ("three", 7)),
    ),
    "node-nested.xml": truth(
        said="tests 5, pass 2, fail 2, skipped 1",
        passed=2,
        failed=2,
        skipped=1,
        named=(("two", 6), ("three", 7)),
    ),
    "phpunit.xml": truth(
        said="Tests: 8, Errors: 1, Failures: 2, Skipped: 1, Incomplete: 1, Risky: 1",
        passed=3,
        failed=3,
        skipped=2,
        named=(
            *(("testAddsWrongly", 8), ("testRaises", 9)),
            ("testData with data set #1", 15),
        ),
    ),
    "pytest.json": truth(
        said="4 failed, 2 passed, 1 skipped, 1 xpassed, 3 errors, 3 rerun; the file "
        "has the test that passed before its tear-down broke only as an error",
        passed=1,
        failed=4,
        skipped=1,
        unexpected_passes=1,
        errors=3,
        counted=2,
        named=(
            *(("test_param[x[1]]", 13), ("test_fail_then_teardown_error", 21)),
            *(("test_strict_xpass", 29), ("test_always_fails", 36)),
        ),
    ),
    "pytest.xml": truth(
        said="as pytest.json; an unexpected pass is a plain pass in JUnit XML",
        passed=2,
        failed=4,
        skipped=1,
        errors=3,
        counted=3,
        named=(
            *(("test_param[x[1]]", 13), ("test_fail_then_teardown_error", 21)),
            *(("test_strict_xpass", None), ("test_always_fails", 36)),
        ),
    ),
    "rspec.xml": truth(
        said="9 examples, 4 failures, 3 pending",
        passed=2,
        failed=4,
        skipped=3,
        named=(
            *(("calc adds wrongly", 3), ("calc raises", 4)),
            *((CALC[1], 8), ("calc same title", 9)),
        ),
    ),
    "xctest.xml": truth(
        said="testAddsWrongly failed; XCTest writes a skipped test as a passed one",
        passed=2,
        failed=1,
        named=(("testAddsWrongly", None),),
    ),
    "unittest.xml": truth(
        said="failures=2, errors=3, skipped=1, expected failures=1, unexpected "
        "successes=1; two of the errors are an import and a setUpClass",
        passed=1,
        failed=4,
        skipped=1,
        expected_failures=1,
        errors=2,
        counted=2,
        named=(
            *(("test_adds_wrongly", 9), ("test_subtests (value=2)", 29)),
            *(("test_raises", 12), ("test_unexpected_pass", 22)),
        ),
    ),
    "vitest-same-name.xml": truth(
        said="Tests 1 failed, 1 passed (2), exit code 1: two tests called adds",
        passed=1,
        failed=1,
        named=(("adds", 2),),
    ),
    "jest-suite-error.xml": truth(
        said="Test Suites: 1 failed; 0 tests; written as an error and as a failure",
        errors=1,
    ),
    "vitest.json": truth(
        said="3 failed, 2 passed, 1 expected fail, 3 skipped, 1 todo (10); second "
        "try (retry x1); Failed Suites 2. The file calls the expected fail passed",
        passed=2,
        failed=3,
        skipped=4,
        flaky=1,
        errors=2,
        named=(("adds", 4), ("declared to fail, passes", None), ("never", 12)),
    ),
    "vitest.xml": truth(
        said="as vitest.json; the XML file does not say that a test took a retry",
        passed=3,
        failed=3,
        skipped=4,
        errors=2,
        counted=2,
        named=(
            ("calc > adds", 4),
            (CALC[1].replace(" ", " > ", 1), None),
            ("never", 12),
        ),
    ),
}

#: Where a file of the collection says something else than its ``expected.json``.
DIFFERENCES: dict[str, tuple[dict[str, int], str]] = {
    "junit-maven/failed/TEST-sample.MixedTest.xml": (
        {"failed": 2, "errors": 0},
        "an exception in a test is a failed test, not an error outside one",
    ),
    "jest/flaky/junit.xml": (
        {"passed": 2, "flaky": 0},
        "jest-junit writes a retried test as a passed one",
    ),
    "vitest/flaky/junit.xml": (
        {"passed": 2, "flaky": 0},
        "Vitest writes a retried test as a passed one in JUnit XML",
    ),
    "playwright/failed/junit.xml": (
        {"passed": 2, "flaky": 0},
        "Playwright writes a flaky test as a passed one in JUnit XML",
    ),
    "playwright/flaky/junit.xml": (
        {"passed": 2, "flaky": 0},
        "Playwright writes a flaky test as a passed one in JUnit XML",
    ),
    "nextest/failed/junit.xml": (
        {"skipped": 0},
        "nextest does not write the tests it leaves out",
    ),
}
#: The lines a reader gives where only another file of the case has the one of the
#: truth: the line of the failure, else the one where the test begins.
LINES: dict[str, tuple[int | None, ...]] = {
    "pytest/flaky/junit.xml": (None,),  # the file has no line at all
    "swift-testing/failed/junit-swift-testing.xml": (None,),  # nor has this one
}


def form(name: str) -> Any:
    """Return the format of a result file, or None before its reader exists."""
    kinds = {".tap": "tap", ".xml": "junit"}
    word = kinds.get(Path(name).suffix) or next(
        (f"{tool}-json" for tool in ("pytest", "playwright", "go") if tool in name),
        "jest-json",
    )
    return next((item for item in readers.Format if item == word), None)


def result_files() -> list[Path]:
    """Return the test result files of the collection that a reader exists for."""
    return [
        path
        for path in sorted(RUNNERS.glob("*/*/*"))
        if path.suffix in (".json", ".xml", ".tap")
        and path.parent.name != "project"
        and path.name not in NO_RESULTS
        and not path.name.startswith(COVERAGE)
        and form(path.name)
    ]


def read(path: Path, root: str | None = "/work", *, exit_code: int | None = 1) -> Any:
    """Read one real file; every run of ``SAMPLES`` ended with a failure."""
    files = [(path.name, path.read_bytes())]
    return readers.read(form(path.name), files, root, exit_code)


def text(form_name: str, content: Any, root: str | None = None) -> Any:
    """Read a made-up file: text, or anything that becomes JSON."""
    raw = content if isinstance(content, str) else json.dumps(content)
    files = [("made-up", raw.encode("utf-8"))]
    return readers.read(readers.Format(form_name), files, root)


def why_open(form_name: str, content: Any) -> str:
    """Return why a result is not complete, or that it is."""
    tests = text(form_name, content).tests
    unfinished = str(tests.state) in ("partial", "unreadable")
    return str(tests.reason) if unfinished else f"complete: {tests.state}"


def failures(form_name: str, content: Any) -> tuple[int, int]:
    """Return how many tests failed and how many errors were outside one."""
    tests = text(form_name, content).tests
    failed = tests.counts.failed if tests.counts else 0
    return failed or 0, tests.errors.number if tests.errors else 0


def changed(tool: str, name: str, change: Callable[[dict[str, Any]], object]) -> Any:
    """Read a real report after one change to it."""
    path = RUNNERS / tool / name
    data = json.loads(path.read_text("utf-8"))
    change(data)
    return text(str(form(path.name)), data, "/work")
