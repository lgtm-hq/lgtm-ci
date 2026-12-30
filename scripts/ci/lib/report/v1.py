# SPDX-License-Identifier: MIT
"""results.v1 from results.v2, and results.v2 from results.v1 (#2123).

``to_v1`` writes what today's scripts write for the same run
(scripts/ci/lib/testing/results.sh); the differences are listed in
docs/contract/results-v2.md. ``from_v1`` serves callers who only have v1: what
v1 does not say stays absent or gets a reason, and nothing is guessed.
"""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from typing import Any

from .codec import DocumentError, build, parse
from .declare import CoverageState, TestsState, bounded
from .figures import Verdict, measured
from .measured import Metric
from .model import Document, Named, Tests

V1_TEXT = 500  # characters of an id or a reason in results.v1
AS_WRITTEN = (None, "coverage.py", "istanbul", "json")
AUDITS = ("osv-scanner",)
NO_REASON = "results.v1 has the status error and gives no reason"
LATER = "a later check"


def to_v1(document: Document) -> str:
    """Return the results.v1 document of a run as JSON text."""
    tests = document.tests
    errors = tests.errors.counted if tests.errors else 0
    counts = {"passed": 0, "failed": errors, "skipped": 0, "total": errors}
    if tests.counts:
        # v1 has no field for a flaky test. It passed in the end, so it counts
        # as passed: the tool, the gates and the report then say the same.
        counts["passed"] = tests.counts.passed + (tests.counts.flaky or 0)
        counts["failed"] += tests.counts.failed
        counts["skipped"] = tests.counts.skipped
        counts["total"] += tests.counts.total
        for name, count in (
            ("xfailed", tests.counts.expected_failures),
            ("xpassed", tests.counts.unexpected_passes),
        ):
            if count is not None:
                counts[name] = count
    timing = document.timing
    value: dict[str, Any] = {
        "tool": document.tool.name,
        "status": _status(document, counts),
        "counts": counts,
        "duration_ms": (timing.duration_ms if timing else None) or 0,
        "artifacts": [
            {"kind": item.kind, "path": item.path}
            for item in document.artifacts
            if item.path
        ],
        "source": {
            "runner": document.source.runner,
            "version": document.source.version,
        },
    }
    if document.leg and document.leg.key:
        value["matrix"] = {"key": document.leg.key, "value": document.leg.leg_id}
    if document.exit_code is not None:
        value["exit_code"] = document.exit_code
    if tests.state is TestsState.PARTIAL:
        value["incomplete"] = tests.reason
    if tests.plan and tests.plan.planned != tests.plan.reported:
        value["tap_plan"] = {
            "planned": tests.plan.planned,
            "reported": tests.plan.reported,
        }
    value |= _lists(tests)
    text = json.dumps(value)
    figures = _figures(document)
    if figures:
        # The digits go in as text: v1 readers pass them on as they are.
        members = ", ".join(f'"{name}": {digits}' for name, digits in figures.items())
        text = f'{text[:-1]}, "coverage": {{{members}}}}}'
    return text + "\n"


def from_v1(text: str | bytes) -> Document:
    """Return the results.v2 document of a results.v1 document.

    Args:
        text: The content of a results.json file.

    Returns:
        The document, without leg members, run and test names v1 does not have.

    Raises:
        DocumentError: When it is no valid results.v1 document, contradicts
            itself, or holds the findings of an audit, which are not tests.
    """
    old = parse(text, parse_float=str)
    if not isinstance(old, dict):
        raise DocumentError("$: expected an object")
    if old.get("tool") in AUDITS:
        raise DocumentError("$.tool: an audit holds findings, not tests")
    source = old.get("source")
    is_coverage = _get(source, "runner") == "collect-coverage"
    new: dict[str, Any] = {
        "schema": "results.v2",
        "source": source,
        "tool": {"name": old.get("tool")},
        "tests": _tests(old, is_coverage),
        "coverage": _coverage(old),
        "artifacts": old.get("artifacts"),
    }
    if "matrix" in old:
        matrix = old["matrix"]
        new["leg"] = {"leg_id": _get(matrix, "value"), "key": _get(matrix, "key")}
    if "exit_code" in old:
        new["exit_code"] = _whole(old, "exit_code")
    if _whole(old, "duration_ms"):
        new["timing"] = {"duration_ms": _whole(old, "duration_ms")}
    failed = new["tests"].get("counts", {}).get("failed")
    if old["status"] == "failed" and not failed and not new.get("exit_code"):
        new["failed_step"] = {"name": LATER}
    return build(new)


def _status(document: Document, counts: dict[str, int]) -> str:
    """Return the status by the rules of results.sh and results-update.sh."""
    tests, coverage = document.tests, document.coverage
    if any(item.verdict is not Verdict.MET for item in coverage.thresholds):
        return "failed"  # the gate runs last and its verdict replaces the others
    broken = (TestsState.MISSING, TestsState.UNREADABLE, TestsState.PARTIAL)
    if tests.state in broken or coverage.state is CoverageState.UNREADABLE:
        return "error"
    if counts["failed"] or document.exit_code or document.failed_step:
        return "failed"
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
            entry["reason"] = _shortened(test.message or "")
        entries.append(entry)
    return {"tests": entries, "omitted": named.omitted}


def _shortened(text: str) -> str:
    """Cut a text as v1 does, with an ellipsis."""
    return text if len(text) <= V1_TEXT else text[: V1_TEXT - 1] + "…"


def _figures(document: Document) -> dict[str, str]:
    """Return v1's percentages as digits, or nothing without a line figure."""
    coverage = document.coverage
    metrics = coverage.metrics
    if metrics is None or coverage.state is CoverageState.UNREADABLE:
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
        and (measured(metric) or metric.percent)
        and (name == "lines" or coverage.format != "kcov")  # v1 has only its lines
    }
    lines = found["lines"]
    if lines and "lines" not in digits:
        digits = {"lines": "0", **digits}  # nothing instrumented is 0 in v1
    return digits if "lines" in digits else {}


def _digits(metric: Metric, form: str | None) -> str:
    """Return a percentage with the digits today's reader of the format gives."""
    if form in AS_WRITTEN and metric.percent:
        return metric.percent
    if form == "coverage.py":
        return repr(100.0 * (metric.covered or 0) / (metric.total or 1))
    # Cobertura and kcov write a rate from 0 to 1, multiplied as a binary number.
    rate = (metric.covered or 0) / (metric.total or 1)
    if metric.percent:
        rate = float(Decimal(metric.percent) / 100)
    return f"{rate * 100:.0f}" if form == "kcov" else f"{rate * 100:.2f}"


def _tests(old: dict[str, Any], is_coverage: bool) -> dict[str, Any]:
    """Return the tests of a v1 document in v2's form."""
    status = old.get("status")
    if status not in ("passed", "failed", "no-tests", "error"):
        raise DocumentError(f"$.status: {status!r} is no results.v1 status")
    counts = _counts(old.get("counts"))
    total = sum(counts.values())
    tests: dict[str, Any] = {"state": "counted", "counts": counts}
    for name in ("expected_failures", "unexpected_passes"):
        if name in old:
            tests[name] = _named(old[name], counts.get(name, 0))
    if "tap_plan" in old:
        tests["plan"] = old["tap_plan"]
    if old.get("incomplete"):
        reason = bounded(str(old["incomplete"]))[0]
        return tests | {"state": "partial", "reason": reason}
    if status == "error":
        return {"state": "unreadable", "reason": NO_REASON}
    if is_coverage and not total:
        return {"state": "not-a-test-job"}
    if (status == "passed" and (counts["failed"] or not total)) or (
        status == "no-tests" and total
    ):
        raise DocumentError(f"$.status: {status} contradicts the counts")
    if not total:
        return {"state": "none-found"}
    return tests


def _counts(given: Any) -> dict[str, int]:
    """Return v1's counts in v2's form; the rest of the total is ``other``."""
    counts = {name: _whole(given, name) for name in ("passed", "failed", "skipped")}
    optional = (("expected_failures", "xfailed"), ("unexpected_passes", "xpassed"))
    counts |= {new: _whole(given, name) for new, name in optional if name in given}
    rest = _whole(given, "total") - sum(counts.values())
    if rest < 0:
        raise DocumentError("$.counts: the counts are more than their total")
    return counts | ({"other": rest} if rest else {})


def _named(listed: Any, count: int) -> dict[str, Any]:
    """Return a v1 list; what it does not name is counted as omitted."""
    entries = _get(listed, "tests") or []
    tests = [
        {"id": _get(entry, "id")}
        | ({"message": _get(entry, "reason")} if _get(entry, "reason") else {})
        for entry in entries
    ]
    return {"tests": tests, "omitted": count - len(tests)}


def _coverage(old: dict[str, Any]) -> dict[str, Any]:
    """Return the coverage of a v1 document in v2's form."""
    if "coverage" not in old:
        return {
            "state": "not-requested",
            "reason": "results.v1 holds no coverage and does not say why",
        }
    if _get(old.get("source"), "runner") == "aggregate-results":
        return {
            "state": "missing",
            "reason": "A merged results.v1 may hold an average, which no job measured",
        }
    figures = {
        name: {"percent": _percent(old["coverage"], name)}
        for name in ("lines", "branches", "functions")
        if _get(old["coverage"], name) is not None
    }
    if old.get("tool") == "pytest" and "branches" in figures:
        # coverage.py's JSON file gave v1 the combined figure as "lines".
        paths = [
            str(_get(item, "path"))
            for item in old.get("artifacts") or []
            if _get(item, "kind") == "coverage"
        ]
        if not paths:
            return {
                "state": "missing",
                "reason": "results.v1 does not say whether its figure is lines "
                "or lines and branches",
            }
        if paths[0].endswith(".json"):
            figures["lines_and_branches"] = figures.pop("lines")
    return {"state": "measured", "metrics": figures}


def _get(value: Any, name: str) -> Any:
    """Return a member of an object, or None."""
    return value.get(name) if isinstance(value, dict) else None


def _whole(value: Any, name: str) -> int:
    """Return a whole number; v1 also allows 1.0."""
    try:
        number = Decimal(str(_get(value, name)))
    except InvalidOperation:
        number = Decimal("NaN")
    if not number.is_finite() or number != int(number) or not 0 <= number < 10**10:
        raise DocumentError(f"$.{name}: expected a whole number from 0")
    return int(number)


def _percent(value: Any, name: str) -> str:
    """Return a v1 percentage as plain digits."""
    given = value[name]
    if isinstance(given, bool) or not isinstance(given, int | str):
        raise DocumentError(f"$.coverage.{name}: expected a number")
    try:
        return f"{Decimal(given):f}"
    except InvalidOperation as error:
        raise DocumentError(f"$.coverage.{name}: expected a number") from error
