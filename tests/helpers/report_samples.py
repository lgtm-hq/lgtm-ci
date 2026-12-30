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


CALC = ("calc adds", "calc declared to fail, passes", "never")
SAMPLES = {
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
}

#: Where a file of the collection says something else than its ``expected.json``.
DIFFERENCES: dict[str, tuple[dict[str, int], str]] = {}
#: The lines a reader gives where only another file of the case has the one of the
#: truth: the line of the failure, else the one where the test begins.
LINES: dict[str, tuple[int | None, ...]] = {}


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


def changed(tool: str, name: str, change: Callable[[dict[str, Any]], object]) -> Any:
    """Read a real report after one change to it."""
    path = RUNNERS / tool / name
    data = json.loads(path.read_text("utf-8"))
    change(data)
    return text(str(form(path.name)), data, "/work")
