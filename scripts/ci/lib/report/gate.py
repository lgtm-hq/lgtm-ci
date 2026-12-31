# SPDX-License-Identifier: MIT
"""Whether a job or a call is red, why, and the outputs its workflow gives (#2123).

``results.decide`` says so, for the gate and for the report: the log, the list of checks
and the comment never tell different things. A number that is
not known is 0 in an output, because callers compare outputs as numbers.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .case import Fact, Job
from .declare import CoverageState, MetricName
from .figures import exact, measured, percentage
from .measured import Metric
from .model import Record
from .results import decide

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
    return judge([Fact(record=record)]).status


def passes(record: Record) -> bool:
    """Tell whether the gate lets this job through."""
    return judge([Fact(record=record)]).passed


def judge(
    facts: Sequence[Fact], overall: Job | None = None, miscount: str = ""
) -> Verdicts:
    """Judge a job, or all jobs of a call together.

    Args:
        facts: One for each expected job. One without a record of its own is red.
        overall: How all jobs ended together, when the workflow knows.
        miscount: Why these are not as many results as the caller expects.

    Returns:
        The decision the report shows, in the words of the outputs.
    """
    found = decide(facts, overall, miscount)
    return Verdicts(found.passed, str(found.status), found.headline)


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
    found = []
    for record in records:
        if record.coverage.state in UNCOVERED:
            continue
        metric = main_figure(record)
        if metric is None:
            return ""
        found.append(metric)
    return digits(min(found, key=exact)) if found else ""


def figures(record: Record) -> dict[str, str]:
    """Return the figure of each metric as the coverage actions name them."""
    return {
        f"{name}-coverage": digits(record.coverage.figure(MetricName(name))) or "n/a"
        for name in ("lines", "branches", "functions", "statements")
    }


def main_figure(record: Record) -> Metric | None:
    """Return the figure ``coverage-threshold`` judges.

    Where several files could not join that figure there is none: the lines do
    not stand in for it.
    """
    for name in MAIN:
        metric = record.coverage.figure(name)
        if name in record.coverage.left_out or (metric and measured(metric)):
            return metric
    return None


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
