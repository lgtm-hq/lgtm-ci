# SPDX-License-Identifier: MIT
"""results.v1 from results.v2 (#2123).

``to_v1`` writes what today's scripts write for the same run
(scripts/ci/lib/testing/results.sh); every difference is listed in
docs/contract/results-v2-v1.md.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from .declare import CoverageState, OnEmpty, TestsState, Verdict
from .figures import measured
from .measured import Metric
from .model import Record
from .tested import Named, Tests

V1_TEXT = 500  # characters of an id or a reason in results.v1
ZERO = ("lcov", "kcov")  # their readers write 0 for 0 of 0 lines
AS_WRITTEN = (None, "coverage.py", "istanbul", "json")


def to_v1(record: Record) -> str:
    """Return the results.v1 record of a run as JSON text."""
    tests = record.tests
    errors = tests.errors.counted if tests.errors else 0
    counts = {"passed": 0, "failed": errors, "skipped": 0, "total": errors}
    if tests.counts:
        # v1 has no field for a flaky test. It passed in the end, so it counts
        # as passed; when flaky tests block, the status says failed.
        counts["passed"] = tests.counts.passed + (tests.counts.flaky or 0)
        counts["failed"] += tests.counts.failed
        # v1 cannot say that a number is not known; it has 0, as it always had.
        counts["skipped"] = tests.counts.skipped or 0
        counts["total"] += tests.counts.total
        for name, count in (
            ("xfailed", tests.counts.expected_failures),
            ("xpassed", tests.counts.unexpected_passes),
        ):
            if count is not None:
                counts[name] = count
    timing = record.timing
    value: dict[str, Any] = {
        "tool": record.tool.name,
        "status": _status(record, counts),
        "counts": counts,
        "duration_ms": (timing.duration_ms if timing else None) or 0,
        "artifacts": [
            {"kind": item.kind, "path": item.path}
            for item in record.artifacts
            if item.path
        ],
        "source": {
            "runner": record.source.runner,
            "version": record.source.version,
        },
    }
    if record.leg and record.leg.key:
        value["matrix"] = {"key": record.leg.key, "value": record.leg.leg_id}
    if record.exit_code is not None:
        value["exit_code"] = record.exit_code
    if tests.state is TestsState.PARTIAL:
        value["incomplete"] = tests.reason
    if tests.plan and tests.plan.planned != tests.plan.reported:
        value["tap_plan"] = {
            "planned": tests.plan.planned,
            "reported": tests.plan.reported,
        }
    value |= _lists(tests)
    text = json.dumps(value)
    figures = _figures(record)
    if figures:
        # The digits go in as text: v1 readers pass them on as they are.
        members = ", ".join(f'"{name}": {digits}' for name, digits in figures.items())
        text = f'{text[:-1]}, "coverage": {{{members}}}}}'
    return text + "\n"


def _status(record: Record, counts: dict[str, int]) -> str:
    """Return the status; "passed" needs a record without a gap that blocks."""
    tests, coverage = record.tests, record.coverage
    broken = (TestsState.MISSING, TestsState.UNREADABLE, TestsState.PARTIAL)
    lost = {CoverageState.UNREADABLE}
    if tests.state is TestsState.NOT_A_TEST_JOB:
        lost.add(CoverageState.MISSING)  # then the coverage is all there was
    if tests.state in broken or coverage.state in lost:
        return "error"
    verdicts = {item.verdict for item in coverage.thresholds}
    if verdicts & {Verdict.MISSED, Verdict.NOT_MEASURED}:
        return "failed"
    if counts["failed"] or record.exit_code or record.failed_step:
        return "failed"
    rule = tests.flaky_tests
    if (tests.errors and tests.errors.number) or (
        rule and rule.verdict is Verdict.MISSED
    ):
        return "failed"  # an error no test counts, or a flaky test that blocks
    if counts["total"] or tests.state is TestsState.NOT_A_TEST_JOB:
        return "passed"
    return "no-tests"


def _lists(tests: Tests) -> dict[str, Any]:
    """Return the two lists v1 has; an empty one is left out."""
    lists: dict[str, Any] = {}
    if tests.expected_failures and tests.expected_failures.tests:
        lists["expected_failures"] = _list(tests.expected_failures, reasons=True)
    if tests.unexpected_passes and tests.unexpected_passes.tests:
        lists["unexpected_passes"] = _list(tests.unexpected_passes, reasons=False)
    return lists


def _list(named: Named, *, reasons: bool) -> dict[str, Any]:
    """Return one list in v1's form."""
    entries = []
    for test in named.tests:
        entry = {"id": _shortened(test.id)}
        if reasons:
            # Without a reason today's reader gives what the test raised.
            entry["reason"] = _shortened(test.reason or test.message or "")
        entries.append(entry)
    return {"tests": entries, "omitted": named.omitted}


def _shortened(text: str) -> str:
    """Cut a text as v1 does, with an ellipsis."""
    return text if len(text) <= V1_TEXT else text[: V1_TEXT - 1] + "…"


def _figures(record: Record) -> dict[str, str]:
    """Return v1's percentages as digits, or nothing without a line figure."""
    coverage = record.coverage
    metrics = coverage.metrics
    if (
        metrics is None
        or coverage.on_empty is OnEmpty.NOT_APPLICABLE
        and (coverage.state is CoverageState.NOTHING_TO_MEASURE)
    ):
        return {}
    found = {
        # v1 calls coverage.py's combined figure "lines".
        "lines": metrics.lines_and_branches or metrics.lines,
        "branches": metrics.branches,
        "functions": metrics.functions,
    }
    digits = {
        name: _digits(metric, coverage.format)
        for name, metric in found.items()
        if metric
        and measured(metric)
        and (name == "lines" or coverage.format != "kcov")  # v1 has only its lines
    }
    if found["lines"] and "lines" not in digits and coverage.format in ZERO:
        digits = {"lines": "0", **digits}
    return digits if "lines" in digits else {}


def _digits(metric: Metric, form: str | None) -> str:
    """Return a percentage with the digits today's reader of the format gives."""
    if form in AS_WRITTEN and metric.percent:
        return metric.percent
    if form == "coverage.py":
        # Plain digits: a tiny figure would else be written as 1.4e-07.
        return f"{Decimal(repr(100.0 * (metric.covered or 0) / (metric.total or 1))):f}"
    # Cobertura and kcov write a rate from 0 to 1, multiplied as a binary number.
    rate = (metric.covered or 0) / (metric.total or 1)
    if metric.percent:
        rate = float(Decimal(metric.percent) / 100)
    if form == "kcov":
        # One job prints the rate with "%.0f"; merged shards are rounded half up.
        return f"{rate * 100:.0f}" if metric.percent else str(int(rate * 100 + 0.5))
    return f"{rate * 100:.2f}"
