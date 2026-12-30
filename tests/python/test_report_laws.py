# SPDX-License-Identifier: MIT
"""The laws hold for every combination of facts, for one job and for several (#2123).

The expectations come from ``report_laws``, which knows only the laws and the
record. No case is named here: a new state joins all combinations by itself.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from itertools import product
from typing import Any

import pytest
import report_build as sample
from assertpy import assert_that
from report import results
from report.table import Fact, Job
from report_laws import (
    STEPS,
    One,
    all_coverage,
    all_tests,
    records,
    wrong_alone,
    wrong_among,
)

JOBS = (None, *(str(job) for job in Job))
TESTS = all_tests()
COVERAGE = all_coverage()


def decide(ones: Sequence[One], overall: str | None = None) -> Any:
    """Return the result the code comes to."""
    facts = [
        Fact(record=one.record, job=Job(one.job) if one.job else None) for one in ones
    ]
    return results.decide(facts, overall=Job(overall) if overall else None)


def report(wrong: list[str]) -> None:
    """Fail with the number of wrong combinations and the first of them."""
    assert_that(wrong[:6]).described_as(f"{len(wrong)} wrong").is_empty()


@pytest.mark.parametrize("job", JOBS)
def test_every_combination_of_facts_of_one_job(job: str | None) -> None:
    """The full product: tests, coverage, exit code, step and GitHub's word."""
    ends = list(product((None, 3), (None, *STEPS)))
    wrong = []
    for record in [None, *records(TESTS.values(), COVERAGE.values(), ends)]:
        one = One(record, job)
        result = decide([one])
        found = wrong_alone(one, result.headline, str(result.box))
        wrong += [f"{result.headline!r}: {why}" for why in found]
    report(wrong)


def some(*names: str) -> list[Any]:
    """Return tests by their names."""
    return [TESTS[name] for name in names]


CLEAN = [(None, None)]
STATES = some("none-found", "missing", "unreadable", "partial", "error")
COUNTS = some(
    "good, 0 failed, None flaky, None",
    "good, 0 failed, 7 flaky, pass",
    "good, 0 failed, 7 flaky, fail",
    "good, 5 failed, None flaky, fail",
    "none good, 0 failed, None flaky, fail",
    "odd, 0 failed, None flaky, None",
    "good, 0 failed, fail, unsaid 7 skipped",
)
NO_TESTS = some("not-a-test-job")
FEW = [COVERAGE[name] for name in ("not-requested", "missed", "missing", "unreadable")]


def for_pairs() -> list[Any]:
    """Return a record for each fact, alone and beside facts of another kind."""
    return [
        None,
        *records([*STATES, *COUNTS], FEW, CLEAN),
        *records([COUNTS[0], *NO_TESTS], COVERAGE.values(), CLEAN),
        *records([COUNTS[0], *STATES], FEW[:1], product((None, 3), (None, *STEPS))),
    ]


def compare(ones: Sequence[One], overall: str | None) -> list[str]:
    """Return what is wrong with the result of several jobs."""
    result = decide(ones, overall)
    if decide(ones[::-1], overall) != result:
        return [f"{result.headline!r}: another order gives another result"]
    found = wrong_among(ones, overall, result.headline, str(result.box))
    jobs = [one.job for one in ones]
    return [f"{jobs}, {overall}, {result.headline!r}: {why}" for why in found]


@pytest.mark.parametrize("overall", JOBS)
def test_every_pair_of_records_with_one_word_for_all(overall: str | None) -> None:
    """A matrix as ``needs`` shows it: the single jobs are not known."""
    ones = [One(record) for record in for_pairs()]
    wrong: list[str] = []
    for index, one in enumerate(ones):
        for two in ones[index:]:
            wrong += compare([one, two], overall)
    report(wrong)


@pytest.mark.parametrize("overall", [None, "failure"])
@pytest.mark.parametrize("job", JOBS)
def test_every_pair_of_jobs_github_shows(job: str | None, overall: str | None) -> None:
    """Each job has its own word, and both orders give one result."""
    few = [None, *records([*STATES, *COUNTS[:4]], FEW[:2], CLEAN)]
    few += records(COUNTS[:1], FEW[2:], CLEAN)
    few += records(
        [COUNTS[0], TESTS["missing"]], FEW[:1], [(3, None), (None, STEPS[0])]
    )
    few += records(NO_TESTS, [COVERAGE["measured"], COVERAGE["met"]], CLEAN)
    few += records([COUNTS[3]], [COVERAGE["unreadable"]], CLEAN)
    wrong: list[str] = []
    for one, (two, other) in product(few, product(few, JOBS)):
        wrong += compare([One(one, job), One(two, other)], overall)
    report(wrong)


def naming(*ids: str, state: str = "counted", **more: Any) -> Any:
    """Return tests with named failures; ``omitted`` and ``cut`` leave names open."""
    omitted, cut = more.get("omitted", 0), more.get("cut", ())
    tests = tuple(sample.tested.Test(id=name, cut=cut) for name in ids)
    named = sample.tested.Named(tests=tests, omitted=omitted)
    counts = sample.counted(3, len(ids) + omitted)
    return replace(
        counts,
        failed=named,
        errors=more.get("errors"),
        state=sample.declare.TestsState(state),
        reason="why" if state == "partial" else None,
    )


def test_the_same_failures_are_said_only_when_all_is_known() -> None:
    """Lists in every condition, for two and for three jobs."""
    lists = [
        naming("a"),
        naming("a", "b"),
        naming("b", "a"),
        naming("a", "c"),
        naming("a", omitted=1),
        naming("a", cut=("id",)),
        naming("a", state="partial"),
        naming("a", errors=TESTS["error"].errors),
        sample.counted(3, 1),
        sample.counted(3),
    ]
    ones = [One(), *(One(sample.record(tests)) for tests in lists)]
    ones += [One(sample.record(lists[1]), "success"), One(None, "skipped")]
    wrong: list[str] = []
    for size in (2, 3):
        for group in product(ones, repeat=size):
            wrong += compare(group, None)
    report(wrong)


@pytest.mark.parametrize("overall", [None, "failure", "cancelled"])
def test_every_three_jobs_of_a_smaller_set(overall: str | None) -> None:
    """Counting goes on beyond two."""
    few = [One(None, job) for job in (None, "failure", "cancelled", "skipped")]
    kept = records([*COUNTS[:4], TESTS["none-found"]], FEW[:2], CLEAN)
    for record in [*kept, sample.record(COUNTS[0], exit_code=3)]:
        few += [One(record), One(record, "success"), One(record, "skipped")]
    wrong: list[str] = []
    for ones in product(few[::3], few[1::3], few):
        wrong += compare(ones, overall)
    report(wrong)
