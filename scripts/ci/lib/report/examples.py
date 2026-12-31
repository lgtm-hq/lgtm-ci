# SPDX-License-Identifier: MIT
"""The page of example reports: every row of the table of results (#2123).

The records are made up; the reports are what ``render`` makes of them.
``generate.py`` writes and checks the page.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from . import codec
from .declare import MetricName
from .model import Record
from .render import render
from .table import ROWS, Job
from .view import Options, line_up

PAGE = "docs/test-reports.md"
SITE = "https://github.example.com"
RUN = f"{SITE}/example/project/actions/runs/1648"
HEAD, MERGE = (
    "8c03896712e689978e81ab63954bc88cfe83d485",
    "7b05ac367b72958fa4543c6b24b6b6823b23f952",
)
WRONG = {
    "id": "tests/test_cart.py::test_total_with_discount",
    "name": "test_total_with_discount",
    "file": "tests/test_cart.py",
    "line": 41,
    "message": "AssertionError: assert 90 == 89",
}
ON_TIME = {
    "id": "tests/test_mail.py::test_mail_is_sent",
    "name": "test_mail_is_sent",
    "file": "tests/test_mail.py",
    "line": 12,
    "message": "TimeoutError: no answer after 5 s",
    "attempts": 2,
}
IMPORT = {
    "id": "tests/test_api.py",
    "file": "tests/test_api.py",
    "line": 3,
    "message": "ModuleNotFoundError: No module named 'httpx'",
}
NOT_HERE = {
    "id": "tests/test_paths.py::test_drive_letters",
    "name": "test_drive_letters",
    "file": "tests/test_paths.py",
    "line": 8,
    "reason": "Skipped: only on Windows",
}
KNOWN = {
    "id": "tests/test_dates.py::test_leap_second",
    "name": "test_leap_second",
    "file": "tests/test_dates.py",
    "line": 77,
    "reason": "the library does not know leap seconds yet",
}
NO_TESTS: dict[str, Any] = {"state": "not-a-test-job"}
FIGURES = {
    "lines": {"covered": 1273, "total": 1326},
    "branches": {"covered": 303, "total": 358},
}
VERSIONS = ("3.12", "3.13", "3.14")


def counted(
    passed: int, failed: int = 0, skipped: int = 0, **more: int
) -> dict[str, Any]:
    """Return tests with counts and no names."""
    counts = {"passed": passed, "failed": failed, "skipped": skipped, **more}
    return {"state": "counted", "counts": counts}


def named(*tests: Mapping[str, Any], omitted: int = 0) -> dict[str, Any]:
    """Return a list of named tests."""
    return {"tests": list(tests), "omitted": omitted}


def record(
    tests: Mapping[str, Any], coverage: Mapping[str, Any] | None = None, **more: Any
) -> Record:
    """Return a record, read as a report file is read."""
    minimums = {
        MetricName(key): value for key, value in more.pop("minimums", {}).items()
    }
    value = {
        "schema": "results.v2",
        "source": {"runner": "example", "version": "example"},
        "tool": {"name": "pytest", "version": "9.2.0"},
        "runtime": {"name": "Python", "version": "3.14.2"},
        "package_manager": {"name": "uv"},
        "run": {
            "id": 1648,
            "attempt": 1,
            "server_url": SITE,
            "repository": "example/project",
            "job_url": f"{RUN}/job/1",
            "head_commit": HEAD,
        },
        "timing": {
            "finished": "2026-12-30T01:48:07Z",
            "duration_ms": 63_400,
            "measures": "wall-clock",
        },
        "tests": tests,
        "coverage": coverage or {"state": "not-requested"},
    }
    found = codec.build(value | more)
    return codec.build(
        codec.plain(found) | {"coverage": codec.plain(found.coverage.judged(minimums))}
    )


@dataclass(frozen=True)
class Example:
    """One example: its state, its records and how the jobs ended."""

    state: str
    title: str
    records: tuple[Record, ...]
    ended: Mapping[str, Job] = field(default_factory=dict)
    fields: str = ""
    extras: str = ""

    def markdown(self) -> str:
        """Return the report."""
        options = Options(
            title=self.title, comment_fields=self.fields, comment_extras=self.extras
        )
        return render(
            line_up(self.records, self.ended),
            options,
            repository=f"{SITE}/example/project",
        )


def one(state: str, title: str, job: Job | None, *args: Any, **more: Any) -> Example:
    """Return the example of a single job."""
    ended = {"job": job} if job else {}
    return Example(state, title, (record(*args, **more),), ended)


def version(
    name: str,
    tests: Mapping[str, Any],
    number: int,
    metrics: Mapping[str, Any] | None = None,
    minimums: Mapping[str, str] | None = None,
) -> Record:
    """Return the record of one job of a matrix over Python versions."""
    coverage = {"state": "measured", "metrics": metrics} if metrics else None
    found = codec.plain(record(tests, coverage, minimums=minimums or {}))
    found["run"]["job_url"] = f"{RUN}/job/{number}"
    found["runtime"]["version"] = f"{name}.1"
    found["leg"] = {
        "leg_id": name,
        "key": "python-version",
        "group": "matrix",
        "members": list(VERSIONS),
    }
    return codec.build(found)


#: The files of a shell coverage that kcov could not all measure.
SHELL = {
    "files": 106,
    "not_measured": [
        {"file": "lib/colours.bash", "why": "unseen"},
        {"file": "lib/posix.sh", "why": "sh-not-followed"},
        {"file": "lib/prompt.zsh", "why": "other-shell"},
    ],
}


def examples() -> tuple[Example, ...]:
    """Return one example for every state, then those for several jobs."""
    failure, success = Job.FAILURE, Job.SUCCESS
    measured = {"state": "measured", "metrics": FIGURES, "format": "coverage.py"}
    blocking = {"flaky_tests": {"choice": "fail", "verdict": "missed"}}
    install = {"name": "Install dependencies", "exit_code": 1, "phase": "before-tests"}
    files = [
        {"kind": "report", "url": f"{RUN}/artifacts/1"},
        {"kind": "coverage", "url": f"{RUN}/artifacts/2"},
    ]
    broken = named(IMPORT) | {"counted": 0}
    first = record(
        counted(1207, 1, 3) | {"failed": named(WRONG), "errors": broken},
        measured,
        minimums={"lines": "95"},
        artifacts=files,
    )
    green = record(
        counted(1208, 0, 1, flaky=1, expected_failures=1)
        | {
            "flaky_tests": {"choice": "pass", "verdict": "met"},
            "flaky": named(ON_TIME),
            "expected_failures": named(KNOWN),
            "skipped": named(NOT_HERE),
        },
        measured,
        minimums={"lines": "95", "branches": "80"},
        artifacts=files,
    )
    no_report = {"state": "missing", "reason": "The tests wrote no report"}
    alone = (
        Example("failed", "A test failed", (first,), {"job": failure}),
        one(
            "flaky-blocks",
            "A flaky test blocks",
            failure,
            counted(1210, flaky=1) | {"flaky": named(ON_TIME)} | blocking,
        ),
        Example("skipped", "A skipped job", (), {"job": Job.SKIPPED}),
        Example("cancelled", "A cancelled job", (), {"job": Job.CANCELLED}),
        one("timed-out", "Out of time", Job.TIMED_OUT, no_report),
        one(
            "unreadable",
            "The report is broken",
            failure,
            {
                "state": "unreadable",
                "reason": "report.xml: no end tag for testsuite in line 214",
            },
        ),
        one(
            "not-finished", "The set-up failed", failure, no_report, failed_step=install
        ),
        one("no-report", "There is no report", failure, no_report),
        one(
            "incomplete",
            "A part is missing",
            failure,
            counted(804)
            | {
                "state": "partial",
                "reason": "1 of 3 shards gave no full result: 2 did not report",
            },
        ),
        one(
            "below-threshold",
            "Too little coverage",
            failure,
            counted(1211),
            measured,
            minimums={"lines": "97"},
        ),
        one(
            "coverage-unreadable",
            "The coverage report is broken",
            failure,
            counted(1211),
            {"state": "unreadable", "reason": "coverage.json: not JSON"},
        ),
        one(
            "job-failed",
            "Another step failed",
            failure,
            counted(1211),
            failed_step={"name": "Check types", "exit_code": 2, "phase": "after-tests"},
        ),
        one(
            "no-coverage",
            "Coverage without a report",
            None,
            NO_TESTS,
            {"state": "missing", "reason": "coverage.json does not exist"},
        ),
        one(
            "coverage-missing",
            "The coverage is missing",
            success,
            counted(1211),
            {"state": "missing", "reason": "coverage.json was not written"},
        ),
        one(
            "no-tests",
            "No tests were found",
            success,
            {"state": "none-found"},
        ),
        one("none-passed", "All tests were skipped", success, counted(0, 0, 3)),
        Example(
            "passed",
            "Everything passed",
            (green,),
            {"job": success},
            "Environment: staging\nBuild: 1648",
            "skipped",
        ),
        one(
            "nothing-to-measure",
            "No code to measure",
            success,
            NO_TESTS,
            {"state": "nothing-to-measure"},
        ),
        one(
            "untold",
            "A command that names no report",
            success,
            {"state": "untold"},
            measured,
            exit_code=0,
        ),
        one(
            "threshold-met",
            "Coverage alone",
            success,
            NO_TESTS,
            measured | {"format": "cobertura", "scope": SHELL},
            minimums={"lines": "95"},
        ),
        one(
            "coverage-only", "Coverage without a threshold", success, NO_TESTS, measured
        ),
    )
    order = [row.state for row in ROWS]
    return (*sorted(alone, key=lambda one: order.index(one.state)), *several())


def several() -> tuple[Example, ...]:
    """Return the examples of a matrix over three Python versions."""
    failure, success = Job.FAILURE, Job.SUCCESS
    old = counted(1210, 1) | {"failed": named(WRONG)}
    versions = [version(name, old, at) for at, name in enumerate(VERSIONS, 1)]
    retried = counted(1210, flaky=1) | {
        "flaky": named(ON_TIME),
        "flaky_tests": {"choice": "pass", "verdict": "met"},
    }
    mixed = (
        version("3.12", retried, 1),
        version("3.13", counted(1211), 2, FIGURES, {"lines": "97"}),
    )
    return (
        Example(
            "failed",
            "🐍 Three versions, the same failure",
            tuple(versions),
            dict.fromkeys(VERSIONS, failure),
        ),
        Example(
            "below-threshold",
            "🐍 Three versions, three results",
            mixed,
            {"3.12": success, "3.13": failure, "3.14": failure},
        ),
    )


INTRODUCTION = """\
<!-- Generated by scripts/ci/lib/report/generate.py from
     scripts/ci/lib/report/examples.py; do not edit. -->
<!-- markdownlint-disable MD013 MD033 MD060 -- reports as they are posted -->

# Test reports

This page shows how lgtm-ci reports a test run on a pull request and in the job
summary: one layout for every language and test tool. The runs are made up. No
workflow writes these reports yet; that is a later step of #2123.

- **The coloured box says the result in words.** Red and green come only from the
  test tool or from a threshold you set. Blue means that nothing was judged.
- **What was not measured is not shown.** There is no "n/a" and no invented 0. In a
  table of several jobs the cell of a job without a report is empty.
- **Percentages are cut to two decimals, never rounded up.** A bar has ten squares,
  and the last one is filled only at 100 %.
- **Test ids are exactly as the tool writes them**, ready to paste.
- **Folded parts name what is inside**, with its number. One click opens them.
- **Your own details** (`comment-fields`, such as environment or build) come first
  in the run details: see [comment fields](comment-fields.md).

The [rules for the results](contract/results-v2-rules.md) say which result applies
when. Below is one example for each of them, then two with several jobs.
"""


def page(_current: str) -> str:
    """Return the page."""
    when = {row.state: row.when for row in ROWS}
    parts = [INTRODUCTION]
    for example in examples():
        about = f"**`{example.state}`**: {when[example.state]}"
        parts.append(f"---\n\n{about}\n\n{example.markdown()}")
    return "\n".join(parts)
