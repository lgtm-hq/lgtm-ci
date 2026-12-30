# SPDX-License-Identifier: MIT
"""Whether a job or a call is red, why, and the outputs its workflow gives (#2123).

This is the one place that says so. The reason is the headline of the report, so the
log, the list of checks and the comment never tell different things. A number that is
not known is 0 in an output, because callers compare outputs as numbers.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .case import Fact, Job
from .declare import CoverageState, MetricName, TestsState, Verdict
from .figures import exact, measured, percentage
from .measured import Metric
from .model import Record
from .results import decide

GOOD = ("passed", "no-tests")
WORST = ("error", "failed", "no-tests", "passed")
UNMET = (Verdict.MISSED, Verdict.NOT_MEASURED)
BROKEN = (TestsState.MISSING, TestsState.UNREADABLE, TestsState.PARTIAL)
UNCOVERED = (CoverageState.NOT_REQUESTED, CoverageState.NOTHING_TO_MEASURE)
MAIN = (MetricName.LINES_AND_BRANCHES, MetricName.LINES)


@dataclass(frozen=True)
class Verdicts:
    """What the gate says about a job or about all jobs of a call."""

    passed: bool
    status: str
    result: str


def status(record: Record) -> str:
    """Return passed, failed, no-tests, or error when the results are not whole."""
    tests, coverage = record.tests, record.coverage
    alone = tests.state is TestsState.NOT_A_TEST_JOB
    lost = (CoverageState.UNREADABLE, *((CoverageState.MISSING,) if alone else ()))
    if tests.state in BROKEN or coverage.state in lost:
        return "error"
    counted = _counted(record)
    rule, errors = tests.flaky_tests, tests.errors
    red = (
        any(item.verdict in UNMET for item in coverage.thresholds)
        or counted["failed"]
        or record.exit_code
        or record.failed_step
        or (errors and errors.number)
        or (rule and rule.verdict is Verdict.MISSED)
    )
    if red:
        return "failed"
    told = tests.state not in (TestsState.NOT_A_TEST_JOB, TestsState.UNTOLD)
    return "no-tests" if told and not counted["total"] else "passed"


def passes(record: Record) -> bool:
    """Tell whether the gate lets this job through."""
    return status(record) in GOOD


def judge(facts: Sequence[Fact], overall: Job | None = None) -> Verdicts:
    """Judge a job, or all jobs of a call together.

    Args:
        facts: One for each expected job. One without a record of its own is red.
        overall: How all jobs ended together, when the workflow knows.

    Returns:
        The verdict. ``result`` is the headline of the report on the same facts.
    """
    found = [status(fact.record) if fact.record else "error" for fact in facts]
    worst = min(found, key=WORST.index)
    ended = [fact.job for fact in facts] + [overall]
    stopped = any(job not in (None, Job.SUCCESS) for job in ended)
    good = all(word in GOOD for word in found) and not stopped
    if stopped and worst in GOOD:
        worst = "failed"
    return Verdicts(good, worst, decide(facts, overall).headline)


def outputs(records: Sequence[Record], verdict: Verdicts) -> dict[str, str]:
    """Return the outputs of a job or a call: its counts, coverage and verdict.

    The counts of several jobs are added. The coverage is that of the job with the
    lowest: an average would hide it behind the others.
    """
    counted = [_counted(record) for record in records]
    sums = {
        f"tests-{name}": str(sum(one[name] for one in counted))
        for name in ("passed", "failed", "skipped", "total", "xfailed", "xpassed")
    }
    lasted = [record.timing.duration_ms or 0 for record in records if record.timing]
    return {
        **sums,
        "coverage-percent": coverage_percent(records),
        "duration-ms": str(sum(lasted)),
        "status": verdict.status,
        "passed": str(verdict.passed).lower(),
        "result": verdict.result,
    }


def job_counts(records: Sequence[Record]) -> str:
    """Return the counts of each job as JSON, with the report they are from."""
    named = {}
    for record in records:
        sent = next((a.name for a in record.artifacts if a.name and a.url), None)
        own = next((a.path for a in record.artifacts if a.path), "")
        place = sent or (record.leg.leg_id if record.leg else "")
        named[f"{place}/{own.rpartition('/')[2]}".rstrip("/")] = record
    return file_counts(named)


def file_counts(records: Mapping[str, Record]) -> str:
    """Return the counts of each record as JSON, by the name of its report."""
    kinds = ("passed", "failed", "skipped", "xfailed")
    counted = {name: _counted(record) for name, record in records.items()}
    found = [
        {"report": name, **{kind: one[kind] for kind in kinds}}
        for name, one in counted.items()
    ]
    return json.dumps(found, separators=(",", ":"))


def coverage_percent(records: Sequence[Record]) -> str:
    """Return the lowest coverage in digits, or nothing where one is missing."""
    figures = []
    for record in records:
        if record.coverage.state in UNCOVERED:
            continue
        metric = main_figure(record)
        if metric is None:
            return ""
        figures.append(metric)
    return digits(min(figures, key=exact)) if figures else ""


def figures(record: Record) -> dict[str, str]:
    """Return the figure of each metric as the coverage actions name them."""
    return {
        f"{name}-coverage": digits(record.coverage.figure(MetricName(name))) or "n/a"
        for name in ("lines", "branches", "functions", "statements")
    }


def main_figure(record: Record) -> Metric | None:
    """Return the figure ``coverage-threshold`` judges."""
    found = (record.coverage.figure(name) for name in MAIN)
    return next((metric for metric in found if metric and measured(metric)), None)


def digits(metric: Metric | None) -> str:
    """Return a percentage without its sign and without zeros at the end."""
    text = (percentage(metric) or "").rstrip("%")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _counted(record: Record) -> dict[str, int]:
    """Return the counts as the outputs name them.

    A test that passed on a retry has passed; the verdict says when that blocks. An
    error outside a test is a failure where the tool counts it as a test.
    """
    counts, errors = record.tests.counts, record.tests.errors
    outside = errors.counted if errors else 0
    if counts is None:
        zero = dict.fromkeys(("passed", "skipped", "xfailed", "xpassed"), 0)
        return {**zero, "failed": outside, "total": outside}
    return {
        "passed": counts.passed + (counts.flaky or 0),
        "failed": counts.failed + outside,
        "skipped": counts.skipped or 0,
        "xfailed": counts.expected_failures or 0,
        "xpassed": counts.unexpected_passes or 0,
        "total": counts.total + outside,
    }
