# SPDX-License-Identifier: MIT
"""What one shard does not know, the whole does not know (#2123).

Every pair and a smaller set of triples of shards, each with a missing shard too.
The expectations are worked out here from the records of the shards alone.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import fields, replace
from itertools import product
from typing import Any

import pytest
import report_build as sample
from assertpy import assert_that
from report import codec, declare, measured, merge, model, results, tested
from report.table import STRENGTH, Fact
from report_laws import LINES, STEPS, all_coverage

ALL = ("1", "2", "3", "4")
BROKEN = ("partial", "missing", "unreadable")
CHOICES = (None, "pass", "fail")


def shard_states() -> list[Any]:
    """Return what a shard can say about its tests, with and without a plan."""
    error = tested.Errors(tests=(tested.Entry(id="a.py"),), omitted=2, counted=1)
    empty = sample.without_counts("none-found", None)
    part = replace(sample.counted(3, 1), state=declare.TestsState.PARTIAL, reason="why")
    kinds = [
        sample.counted(3),
        sample.counted(3, flaky=0, other=0),
        sample.counted(3, flaky=2, other=1),
        sample.counted(3, 1, 2, flaky=0),
        sample.counted(skipped=2),
        replace(empty, errors=error),
        empty,
        part,
        *(sample.without_counts(name) for name in BROKEN),
    ]
    silent = replace(sample.counted(3), unreported=(declare.Unreported.FLAKY,))
    kinds.append(silent)
    return kinds + [
        replace(
            kind,
            plan=tested.Plan(planned=9 if kind.state == "partial" else 8, reported=8),
        )
        for kind in kinds
    ]


def shard(index: int, tests: Any, members: tuple[str, ...], **more: Any) -> Any:
    """Return the record of one shard, with a link and a time of its own."""
    found = sample.leg(str(index), members, tests, group="shards", **more)
    # The first shard starts last and the second one runs longest.
    timing = model.Timing(
        started=f"2026-12-30T01:00:{50 - 10 * index}Z",
        duration_ms=(7_000, 90_000, 3_000)[index - 1],
        measures=declare.Clock.WALL_CLOCK,
    )
    run = replace(found.run, job_url=f"https://example.com/{index}")
    return replace(found, run=run, timing=timing)


def join(parts: Sequence[tuple[Any, dict[str, Any]]], gone: bool, **more: Any) -> Any:
    """Return the records of shards and their merged record."""
    members = ALL[: len(parts) + gone]
    records = [
        shard(index, tests, members, **own)
        for index, (tests, own) in enumerate(parts, 1)
    ]
    whole = merge.shards(records, **more)
    if merge.shards(records[::-1], **more) != whole:
        raise AssertionError("another order gives another record")
    return records, whole


def count(tests: Any, name: str) -> int | None:
    """Return a count of a shard; where no test was found, there are 0."""
    if tests.counts is None:
        return 0 if tests.state == "none-found" else None
    value: int | None = getattr(tests.counts, name)
    return value


def time_of_all(records: list[Any]) -> Any:
    """Return the time from the first start to the last end, in seconds of the hour."""
    starts = [int(record.timing.started[17:19]) for record in records]
    ends = [
        start + record.timing.duration_ms // 1000
        for start, record in zip(starts, records, strict=True)
    ]
    return model.Timing(
        started=f"2026-12-30T01:00:{min(starts)}Z",
        duration_ms=(max(ends) - min(starts)) * 1000,
        measures=declare.Clock.WALL_CLOCK,
    )


def wrong_tests(records: list[Any], whole: Any, gone: bool) -> list[str]:
    """Compare the tests of the whole with those of its shards."""
    tests = [record.tests for record in records]
    complete = not gone and not any(one.state in BROKEN for one in tests)
    wrong = []
    if (whole.tests.state in BROKEN) is complete:
        wrong.append(f"the state is {whole.tests.state}")
    if whole.tests.counts:
        for item in fields(tested.Counts):
            values = [count(one, item.name) for one in tests]
            total = sum(value or 0 for value in values)
            always = item.name in ("passed", "failed", "skipped")
            known = always or total or (complete and None not in values)
            if getattr(whole.tests.counts, item.name) != (total if known else None):
                wrong.append(f"{item.name} of {values}")
    elif any(one.counts for one in tests):
        wrong.append("the counts are lost")
    plans = [one.plan for one in tests]
    if (whole.tests.plan is not None) != (complete and None not in plans):
        wrong.append(f"the plan is {whole.tests.plan}")
    errors = sum(one.errors.number for one in tests if one.errors)
    if (whole.tests.errors.number if whole.tests.errors else 0) != errors:
        wrong.append("errors are lost")
    if whole.timing != (time_of_all(records) if complete else None):
        wrong.append(f"the time is {whole.timing}")
    if whole.run.job_url and len(records) + gone > 1:
        wrong.append("the link of one shard is shown for all")
    return wrong


def wrong_end(records: list[Any], whole: Any, gone: bool) -> list[str]:
    """Compare exit code, step, verdict and box with those of the shards."""
    codes = [record.exit_code for record in records]
    steps = [record.failed_step for record in records if record.failed_step]
    wrong = []
    bad = [code for code in codes if code]
    code = bad[0] if bad else 0 if not gone and None not in codes else None
    if whole.exit_code != code or whole.failed_step != (steps[0] if steps else None):
        wrong.append(f"exit code {whole.exit_code}, step {whole.failed_step}")
    rules = [record.tests.flaky_tests for record in records]
    if rules[0] and rules[0].choice == "fail":
        verdict = str(whole.tests.flaky_tests.verdict)
        flaky = whole.tests.counts.flaky if whole.tests.counts else None
        want = "missed" if flaky else "met" if flaky == 0 else "not-measured"
        if any(rule.verdict == "missed" for rule in rules) and verdict != "missed":
            wrong.append("a blocking shard no longer blocks")
        if verdict != want:
            wrong.append(f"verdict {verdict} with {flaky} flaky")
    red = STRENGTH[0]
    boxes = [results.decide([Fact(record=record)]).box for record in records]
    joined = results.decide([Fact(record=whole)])
    if red in boxes and joined.box is not red:
        wrong.append(f"red became {joined}")
    if codec.loads(codec.dumps(whole)) != whole:
        wrong.append("the record does not survive the file")
    return wrong


def check(parts: Sequence[tuple[Any, dict[str, Any]]], gone: bool) -> list[str]:
    """Return what is wrong with the merged record of some shards."""
    records, whole = join(parts, gone)
    wrong = wrong_tests(records, whole, gone) + wrong_end(records, whole, gone)
    states = [str(tests.state) for tests, _ in parts]
    return [f"{states}, {parts}, {gone}: {why}" for why in wrong]


def chosen(tests: Any, choice: str | None) -> Any:
    """Return tests with the caller's choice, which all shards share."""
    return sample.flaky_rule(tests, choice) if choice else tests


@pytest.mark.parametrize("gone", [False, True])
@pytest.mark.parametrize("choice", CHOICES)
def test_every_pair_of_shards(choice: str | None, gone: bool) -> None:
    """Tests in every state, with and without a plan, and every end."""
    tests = [chosen(one, choice) for one in shard_states()]
    wrong = []
    for one in tests:
        wrong += check([(one, {})], gone)
    for first, second in product(tests, repeat=2):
        wrong += check([(first, {}), (second, {})], gone)
    ends = [{"exit_code": 0}, {"exit_code": 3}, *({"failed_step": s} for s in STEPS)]
    for one, own, other in product(tests[:11], ends, [{}, *ends]):
        wrong += check([(one, own), (tests[0], other)], gone)
    assert_that(wrong[:4]).described_as(f"{len(wrong)} wrong").is_empty()


@pytest.mark.parametrize("choice", CHOICES)
def test_three_shards_of_a_smaller_set(choice: str | None) -> None:
    """Adding goes on beyond two."""
    tests = [chosen(one, choice) for one in shard_states()]
    few = [tests[index] for index in (0, 1, 2, 3, 6, 8, 11, 13)]
    wrong = []
    for three in product(few, repeat=3):
        wrong += check([(one, {"exit_code": 0}) for one in three], gone=False)
    assert_that(wrong[:4]).described_as(f"{len(wrong)} wrong").is_empty()


COVERED = {
    name: found
    for name, found in all_coverage().items()
    if name in list(declare.CoverageState)
}


def state_of_all(names: Sequence[str], merged: str | None, gone: bool) -> str:
    """Say what is known about the coverage of a whole run."""
    present = {*names, *([merged] if merged else [])}
    if "unreadable" in present:
        return "unreadable"
    asked = {name for name in names if name != "not-requested"}
    if not asked and merged in (None, "not-requested"):
        return "not-requested"
    silent = asked and "not-requested" in names
    if gone or silent or "missing" in present:
        return "missing"
    if merged == "measured":
        return "measured"
    nothing = set(names) == {"nothing-to-measure"}
    if nothing or (not asked and merged == "nothing-to-measure"):
        return "nothing-to-measure"
    return "missing"  # some shards measured, and nobody merged their files


@pytest.mark.parametrize("gone", [False, True])
@pytest.mark.parametrize("judged", [False, True])
def test_every_coverage_of_shards_and_of_the_merged_files(
    judged: bool, gone: bool
) -> None:
    """The worst of all that is said wins, and thresholds are always judged."""
    wrong = []
    for size in (1, 2, 3):
        for names in product(COVERED, repeat=size):
            for merged in (None, *COVERED):
                own = [COVERED[name] for name in names]
                if judged:
                    own = [one.judged({LINES: "50"}) for one in own]
                parts = [(sample.counted(1), {"coverage": one}) for one in own]
                more = {"coverage": COVERED[merged]} if merged else {}
                _, whole = join(parts, gone, **more)
                want = state_of_all(names, merged, gone)
                verdicts = [str(item.verdict) for item in whole.coverage.thresholds]
                fine = "met" if want == "measured" else "not-measured"
                if str(whole.coverage.state) != want:
                    wrong.append(f"{names}, {merged}: {whole.coverage}, not {want}")
                if verdicts != ([fine] if judged else []):
                    wrong.append(f"{names}, {merged}: verdicts {verdicts}")
                if want in ("missing", "unreadable") and not whole.coverage.reason:
                    wrong.append(f"{names}, {merged}: no reason")
    assert_that(wrong[:4]).described_as(f"{len(wrong)} wrong").is_empty()


def test_a_single_shard_keeps_its_link_and_a_figure_its_exact_value() -> None:
    """With one member, the shard is the whole."""
    figure = measured.Metric(covered=1, total=2, percent="50.0")
    parts = [(sample.counted(1), {"coverage": sample.NO_COVERAGE})]
    records, whole = join(parts, False, coverage=sample.coverage(lines=figure))
    assert_that(whole.run).is_equal_to(records[0].run)
    assert_that(whole.coverage.metrics.lines).is_equal_to(figure)
