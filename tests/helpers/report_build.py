# SPDX-License-Identifier: MIT
"""Make-believe results.v2 documents for the tests of scripts/ci/lib/report."""

from __future__ import annotations

import sys
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
LIB = ROOT / "scripts" / "ci" / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

declare: Any = import_module("report.declare")
figures: Any = import_module("report.figures")
measured: Any = import_module("report.measured")
model: Any = import_module("report.model")

COMMIT = "0123456789abcdef0123456789abcdef01234567"


def counted(passed: int = 0, failed: int = 0, skipped: int = 0, **more: int) -> Any:
    """Return tests with counts and no names."""
    counts = model.Counts(passed=passed, failed=failed, skipped=skipped, **more)
    return model.Tests(state=declare.TestsState.COUNTED, counts=counts)


def failing(*ids: str, message: str = "boom", passed: int = 1) -> Any:
    """Return tests of which the named ones failed."""
    tests = tuple(model.Test(id=name, message=message) for name in ids)
    return replace(
        counted(passed, len(ids)),
        failed=model.Named(tests=tests, omitted=0),
    )


def without_counts(state: str, reason: str | None = "why") -> Any:
    """Return tests in a state that has no counts."""
    return model.Tests(state=declare.TestsState(state), reason=reason)


def coverage(minimum: str | None = None, form: str = "lcov", **metrics: Any) -> Any:
    """Return measured coverage, judged on its first metric when asked."""
    thresholds: tuple[measured.Threshold, ...] = ()
    if minimum is not None:
        name = declare.MetricName(next(iter(metrics)))
        verdict = figures.judge(metrics[name], minimum)
        thresholds = (
            measured.Threshold(metric=name, minimum=minimum, verdict=verdict),
        )
    return measured.Coverage(
        state=declare.CoverageState.MEASURED,
        format=form,
        metrics=measured.Metrics(**metrics),
        thresholds=thresholds,
    )


NO_COVERAGE: Any = measured.Coverage(state=declare.CoverageState.NOT_REQUESTED)


def document(tests: Any = None, **more: Any) -> Any:
    """Return a document; every field can be given."""
    values: dict[str, Any] = {
        "schema": "results.v2",
        "source": model.Source(runner="run-sample", version="abc"),
        "tool": measured.Tool(name="sample"),
        "tests": tests or counted(3),
        "coverage": NO_COVERAGE,
    }
    return model.Document(**(values | more))


def leg(
    name: str,
    members: tuple[str, ...],
    tests: Any = None,
    *,
    attempt: int = 1,
    group: str = "matrix",
    **more: Any,
) -> Any:
    """Return the document of one job of a group."""
    return document(
        tests,
        run=model.Run(id=7, attempt=attempt, head_commit=COMMIT),
        leg=model.Leg(leg_id=name, group=declare.Group(group), members=members),
        **more,
    )
