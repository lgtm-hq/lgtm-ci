# SPDX-License-Identifier: MIT
"""Make-believe results.v2 records for the tests of scripts/ci/lib/report."""

from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
LIB = ROOT / "scripts" / "ci" / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

declare: Any = import_module("report.declare")
figures: Any = import_module("report.figures")
measured: Any = import_module("report.measured")
model: Any = import_module("report.model")
tested: Any = import_module("report.tested")

COMMIT = "0123456789abcdef0123456789abcdef01234567"


def counted(passed: int = 0, failed: int = 0, skipped: int = 0, **more: int) -> Any:
    """Return tests with counts and no names."""
    counts = tested.Counts(passed=passed, failed=failed, skipped=skipped, **more)
    return tested.Tests(state=declare.TestsState.COUNTED, counts=counts)


def failing(*ids: str, message: str = "boom", passed: int = 1) -> Any:
    """Return tests of which the named ones failed."""
    tests = tuple(tested.Test(id=name, message=message) for name in ids)
    return replace(
        counted(passed, len(ids)),
        failed=tested.Named(tests=tests, omitted=0),
    )


def without_counts(state: str, reason: str | None = "why") -> Any:
    """Return tests in a state that has no counts."""
    return tested.Tests(state=declare.TestsState(state), reason=reason)


def coverage(minimum: str | None = None, form: str = "lcov", **metrics: Any) -> Any:
    """Return measured coverage, judged on its first metric when asked."""
    found = measured.Coverage(
        state=declare.CoverageState.MEASURED,
        format=form,
        metrics=measured.Metrics(**metrics),
    )
    if minimum is None:
        return found
    return found.judged({declare.MetricName(next(iter(metrics))): minimum})


def flaky_rule(tests: Any, choice: str) -> Any:
    """Return the tests with the caller's choice for flaky ones, judged."""
    rule = declare.FlakyTests(choice)
    count = tests.counts.flaky if tests.counts else None
    verdict = figures.judge_flaky(rule, count)
    return replace(tests, flaky_tests=tested.FlakyRule(choice=rule, verdict=verdict))


NO_COVERAGE: Any = measured.Coverage(state=declare.CoverageState.NOT_REQUESTED)


def record(tests: Any = None, **more: Any) -> Any:
    """Return a record; every field can be given."""
    values: dict[str, Any] = {
        "schema": "results.v2",
        "source": model.Source(runner="run-sample", version="abc"),
        "tool": measured.Tool(name="sample"),
        "tests": tests or counted(3),
        "coverage": NO_COVERAGE,
    }
    return model.Record(**(values | more))


def leg(
    name: str,
    members: tuple[str, ...],
    tests: Any = None,
    *,
    attempt: int = 1,
    group: str = "matrix",
    **more: Any,
) -> Any:
    """Return the record of one job of a group."""
    return record(
        tests,
        run=model.Run(id=7, attempt=attempt, head_commit=COMMIT),
        leg=model.Leg(leg_id=name, group=declare.Group(group), members=members),
        **more,
    )


def pythons() -> list[Any]:
    """Return this Python and Python 3.10, which a test shows as skipped if missing."""
    found = shutil.which("python3.10")
    uv = shutil.which("uv")
    if found is None and uv:
        command = [uv, "python", "find", "--no-python-downloads", "3.10"]
        done = subprocess.run(command, capture_output=True, text=True, check=False)
        found = done.stdout.strip() if done.returncode == 0 else None
    missing = pytest.mark.skip(reason="no Python 3.10 on this machine")
    return [
        pytest.param(sys.executable, id="this"),
        pytest.param(found, id="3.10", marks=[] if found else [missing]),
    ]


def isolated(python: str, script: str, *arguments: str) -> str:
    """Run a script as a runner does and return what it prints."""
    head = "import sys; sys.path.insert(0, sys.argv[1]);"
    done = subprocess.run(
        [python, "-I", "-c", head + script, str(LIB), *arguments],
        capture_output=True,
        text=True,
        check=False,
    )
    return done.stdout + done.stderr
