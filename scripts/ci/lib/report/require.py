# SPDX-License-Identifier: MIT
"""``require``: every result is green, or which one is not and why (#2123).

Whoever reads this sees a red check and nothing else, so each line names the call, the
job, the reason and what helps.
"""

from __future__ import annotations

from . import gate, publish
from .accepted import accepted
from .given import Given
from .table import Job
from .view import Entry


def judged(given: Given) -> tuple[list[str], list[str]]:
    """Return the names of the results that count, and what stops the check."""
    found = accepted(given, together=False)
    wrong = [f"{name}: {why}" for name, why in found.problems.items()]
    wrong += [
        f"{file}: the audit failed" for file, ok in found.audits.items() if not ok
    ]
    for call in found.calls:
        jobs = publish.together(given, call, {})
        wrong += _bad_jobs(given, call.name, jobs.entries, jobs.overall)
    if found.miscount:
        wrong.append(f"results-expected-count: {found.counted}")
    if not (found.names or wrong):
        wrong.append("no artifact fits the pattern, so there is no result")
    return found.names, wrong


def _bad_jobs(
    given: Given, call: str, entries: tuple[Entry, ...], overall: Job | None
) -> list[str]:
    """Say of each job that stops the check which one it is, and why."""
    now, wrong = given.whole("GITHUB_RUN_ATTEMPT", 10**6) or 1, []
    for entry in entries:
        verdict, record = gate.judge([entry], overall), entry.record
        if verdict.passed:
            continue
        why = [verdict.result]
        own = record.run if record and record.source != publish.STAND_IN else None
        if own and own.attempt < now:
            why.append(
                f"from attempt {own.attempt} of {now}: the job left no new result since"
            )
        reason = record.tests.reason if record else "the job left no result"
        who = call if len(entries) == 1 else f"{call}, job {entry.name}"
        wrong.append(f"{who}: {'. '.join([*why, *([reason] if reason else [])])}")
    return wrong
