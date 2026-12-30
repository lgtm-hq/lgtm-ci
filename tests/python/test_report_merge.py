# SPDX-License-Identifier: MIT
"""Several jobs: added, kept apart, replaced or missing, in any order (#2123)."""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import fields, replace
from itertools import permutations
from typing import Any

import pytest
import report_build as sample
from assertpy import assert_that
from report import codec, declare, limits, measured, merge, model, render, tested, view

THREE = ("1", "2", "3")


def shards(records: Any, coverage: Any = None) -> Any:
    """Return the merged shards, untyped: the tests know what is there."""
    return merge.shards(records, coverage=coverage)


def collect(records: Any) -> Any:
    """Return the jobs of a matrix, untyped as above."""
    return merge.collect(records)


def shard(name: str, tests: Any = None, **more: Any) -> Any:
    """Return the record of one of three shards."""
    return sample.leg(name, THREE, tests, group="shards", **more)


def random_tests(dice: random.Random) -> Any:
    """Return tests with random counts and some of the failed ones named."""
    counts = tested.Counts(
        passed=dice.randint(1, 99),
        failed=dice.randint(0, 80),
        skipped=dice.randint(0, 9),
        flaky=dice.choice([None, 0, 4]),
        other=dice.choice([None, 2]),
    )
    listed = min(counts.failed, dice.randint(0, 50))
    names = tuple(tested.Test(id=f"t{dice.random()}") for _ in range(listed))
    named = tested.Named(tests=names, omitted=counts.failed - listed)
    return tested.Tests(
        state=declare.TestsState.COUNTED,
        counts=counts,
        failed=dice.choice([None, named]),
        errors=dice.choice([None, tested.Errors(tests=(), omitted=3, counted=1)]),
    )


def test_shards_add_up_and_their_order_never_matters() -> None:
    """Each count is the sum, no failed test is lost, and the result is valid."""
    dice = random.Random(2123)
    for _ in range(100):
        parts = [shard(name, random_tests(dice)) for name in THREE]
        whole = shards(parts)
        for item in fields(tested.Counts):
            added = sum(getattr(p.tests.counts, item.name) or 0 for p in parts)
            assert_that(getattr(whole.tests.counts, item.name) or 0).is_equal_to(added)
        if whole.tests.failed:
            number = whole.tests.failed.number
            assert_that(number).is_equal_to(whole.tests.counts.failed)
        assert_that(codec.loads(codec.dumps(whole))).is_equal_to(whole)
        for order in permutations(parts):
            assert_that(shards(order)).is_equal_to(whole)


def test_an_outcome_a_shard_does_not_know_stays_unknown() -> None:
    """Unknown is not 0: only the word of every shard makes it 0."""
    silent = [shard(name) for name in THREE]
    assert_that(shards(silent).tests.counts.flaky).is_none()
    parts = [shard("1", sample.counted(1, flaky=0)), *silent[1:]]
    assert_that(shards(parts).tests.counts.flaky).is_none()
    parts[1] = shard("2", sample.counted(1, flaky=2))
    assert_that(shards(parts).tests.counts.flaky).is_equal_to(2)
    assert_that(shards(parts).tests.unreported).is_empty()
    silent_part = limits.without_unknown(sample.counted(1), (declare.Unreported.FLAKY,))
    parts[2] = shard("3", silent_part)
    assert_that(shards(parts).tests.unreported).contains(declare.Unreported.FLAKY)
    known = [shard(name, sample.counted(1, flaky=0)) for name in THREE]
    assert_that(shards(known).tests.counts.flaky).is_equal_to(0)
    assert_that(shards(known[:2]).tests.counts.flaky).is_none()


def test_what_one_shard_does_not_know_is_not_known_in_the_sum() -> None:
    """The number and the names of the other shard would look like all there are."""
    known = replace(
        sample.counted(3, skipped=2),
        skipped=tested.Named(
            tests=(tested.Test(id="a"), tested.Test(id="b")), omitted=0
        ),
    )
    gap = (declare.Unreported.SKIPPED,)
    silent = limits.without_unknown(sample.counted(3), gap)
    for order in ((known, silent), (silent, known)):
        merged = shards(
            [shard(str(i), part) for i, part in enumerate((*order, known), 1)]
        )
        assert_that(merged.tests.counts.passed).is_equal_to(9)
        assert_that(merged.tests.counts.skipped).is_none()
        assert_that(merged.tests.skipped).is_none()
        report = render.render([view.Entry(record=merged, name="shards")])
        assert_that(report).contains("🧮 Counted", "does not say which tests were skip")
        for word in ("Skipped |", "Total"):
            assert_that(report).does_not_contain(word)


def test_a_missing_shard_makes_the_result_partial_and_is_named() -> None:
    """The counts that did arrive are kept."""
    whole = shards([shard("3"), shard("1", sample.without_counts("missing"))])
    assert_that(whole.tests.state).is_equal_to(declare.TestsState.PARTIAL)
    assert_that(whole.tests.reason).is_equal_to(
        "2 of 3 shards gave no full result: 2 did not report; 1: why"
    )
    assert_that(whole.tests.counts.passed).is_equal_to(3)


def test_shards_without_any_test_are_none_found() -> None:
    """An empty run stays an empty run."""
    empty = sample.without_counts("none-found", None)
    whole = shards([shard(name, empty) for name in THREE])
    assert_that(whole.tests.state).is_equal_to(declare.TestsState.NONE_FOUND)
    mixed = shards([shard("1", empty), shard("2", empty), shard("3")])
    assert_that(mixed.tests.state).is_equal_to(declare.TestsState.COUNTED)


def test_coverage_of_shards_is_never_added() -> None:
    """The totals are left out with a reason; merged raw files are taken."""
    figure = sample.coverage(lines=measured.Metric(covered=1, total=2))
    parts = [shard(name, coverage=figure) for name in THREE]
    left_out = shards(parts).coverage
    assert_that(left_out.state).is_equal_to(declare.CoverageState.MISSING)
    assert_that(left_out.metrics).is_none()
    assert_that(shards(parts, coverage=figure).coverage).is_equal_to(figure)
    plain = shards([shard(name) for name in THREE]).coverage
    assert_that(plain.state).is_equal_to(declare.CoverageState.NOT_REQUESTED)


def test_the_thresholds_outlive_the_merge() -> None:
    """Judged by the merged figure, and unmet without one."""
    figure = measured.Metric(covered=1, total=2)
    parts = [
        shard(name, coverage=sample.coverage("60", lines=figure)) for name in THREE
    ]
    unmet = shards(parts).coverage.thresholds[0]
    assert_that(unmet.verdict).is_equal_to(declare.Verdict.NOT_MEASURED)
    merged = sample.coverage(lines=measured.Metric(covered=3, total=4))
    judged = shards(parts, coverage=merged).coverage.thresholds[0]
    assert_that((judged.minimum, judged.verdict)).is_equal_to(
        ("60", declare.Verdict.MET)
    )
    other = shard("1", coverage=sample.coverage("70", lines=figure))
    with pytest.raises(merge.MergeError, match="differ in the coverage thresholds"):
        shards([other, *parts[1:]])


def test_shards_without_code_to_measure_keep_the_callers_choice() -> None:
    """Nothing to measure in every shard is nothing to measure at all."""
    empty = measured.Coverage(
        state=declare.CoverageState.NOTHING_TO_MEASURE,
        on_empty=declare.OnEmpty.NOT_APPLICABLE,
    ).judged({declare.MetricName.LINES: "80"})
    whole = shards([shard(name, coverage=empty) for name in THREE])
    assert_that(whole.coverage).is_equal_to(empty)


def test_the_choice_for_flaky_tests_is_judged_on_the_whole() -> None:
    """One shard with a flaky test is enough, and the choice must be one."""
    clean = sample.flaky_rule(sample.counted(1, flaky=0), "fail")
    flaky = sample.flaky_rule(sample.counted(1, flaky=1), "fail")
    whole = shards([shard("1", clean), shard("2", flaky), shard("3", clean)])
    assert_that(whole.tests.flaky_tests.verdict).is_equal_to(declare.Verdict.MISSED)
    allowed = sample.flaky_rule(sample.counted(1, flaky=1), "pass")
    with pytest.raises(merge.MergeError, match="differ in flaky-tests"):
        shards([shard("1", clean), shard("2", allowed)])


def test_a_missing_shard_leaves_what_only_the_whole_has_unknown() -> None:
    """No exit code 0, no time and no plan for a run of which a part is missing."""
    tests = replace(sample.counted(3), plan=tested.Plan(planned=3, reported=3))
    parts = [
        replace(timed(name, "2026-12-30T01:00:00Z"), exit_code=0, tests=tests)
        for name in THREE
    ]
    whole = shards(parts)
    assert_that((whole.exit_code, whole.tests.plan.planned)).is_equal_to((0, 9))
    short = shards(parts[:2])
    assert_that((short.exit_code, short.timing, short.tests.plan)).is_equal_to(
        (None, None, None)
    )


def test_too_many_files_are_refused_not_dropped() -> None:
    """The caller learns it, instead of a list that looks complete."""
    files = (model.Artifact(kind="tap", path="a"),) * (declare.MAX_FILES // 2)
    with pytest.raises(merge.MergeError, match="artifacts: more than 12800 entries"):
        shards([shard(name, artifacts=files) for name in THREE])


def test_a_conflict_in_a_replaced_attempt_does_not_matter() -> None:
    """Only the attempt that counts must be clear, in any order."""
    parts = [
        shard("1"),
        shard("1", sample.counted(4)),
        shard("1", sample.counted(5), attempt=2),
    ]
    for order in permutations(parts):
        jobs = collect(order)
        assert_that(jobs.records[0].tests.counts.passed).is_equal_to(5)


def timed(name: str, start: str | None, clock: str | None = "wall-clock") -> Any:
    """Return a shard that ran for ten seconds."""
    timing = model.Timing(
        started=start,
        finished=start and start.replace("T01:", "T02:"),
        duration_ms=10_000,
        measures=declare.Clock(clock) if clock else None,
    )
    return shard(name, timing=timing)


def test_shards_take_the_time_from_first_start_to_last_end() -> None:
    """Parallel shards do not add their time up."""
    parts = [
        timed("1", "2026-12-30T01:00:05Z"),
        timed("2", "2026-12-30T01:00:00.5Z"),
        timed("3", "2026-12-30T01:00:01Z"),
    ]
    timing = shards(parts).timing
    assert_that(timing.started).is_equal_to("2026-12-30T01:00:00.5Z")
    assert_that(timing.finished).is_equal_to("2026-12-30T02:00:05Z")
    assert_that(timing.duration_ms).is_equal_to(14_500)


def test_times_that_cannot_be_combined_are_left_out() -> None:
    """Only added test times add up; an unknown clock gives nothing."""
    added = [timed(name, None, "sum-of-tests") for name in THREE]
    assert_that(shards(added).timing.duration_ms).is_equal_to(30_000)
    unknown = [timed(name, None, None) for name in THREE]
    assert_that(shards(unknown).timing).is_none()
    assert_that(shards([*added[:2], shard("3")]).timing).is_none()


def test_shards_keep_exit_code_step_files_and_plan() -> None:
    """The first failure counts, and every file is listed."""
    file = model.Artifact(kind="tap", path="a.tap")
    step = model.FailedStep(name="Tests")
    tests = replace(sample.counted(3), plan=tested.Plan(planned=3, reported=3))
    parts = [
        shard("1", tests, exit_code=0, artifacts=(file,)),
        shard("2", tests, exit_code=2, artifacts=(file,), failed_step=step),
        shard("3", tests, exit_code=1),
    ]
    whole = shards(parts)
    assert_that(whole.exit_code).is_equal_to(2)
    assert_that(whole.failed_step).is_equal_to(step)
    assert_that(whole.artifacts).is_equal_to((file, file))
    assert_that(whole.tests.plan).is_equal_to(tested.Plan(planned=9, reported=9))
    assert_that(shards([parts[0], shard("2")]).exit_code).is_none()


def test_shards_with_different_versions_record_it() -> None:
    """No version is chosen silently."""
    parts = [
        shard("1", tool=measured.Tool(name="sample", version="1")),
        shard("2", tool=measured.Tool(name="sample", version="2")),
        shard("3", tool=measured.Tool(name="sample", version="1")),
    ]
    whole = shards(parts)
    assert_that(whole.tool).is_equal_to(measured.Tool(name="sample"))
    note = whole.disagreements[0]
    assert_that([claim.value for claim in note.claims]).is_equal_to(
        ["sample 1", "sample 2"]
    )
    assert_that(note.claims[0].source).is_equal_to("1, 3")


def test_a_version_only_some_shards_know_is_no_disagreement() -> None:
    """Saying nothing is not saying something else."""
    python = measured.Tool(name="Python", version="3.13")
    whole = shards([shard("1", runtime=python), shard("2"), shard("3")])
    assert_that(whole.runtime).is_equal_to(python)
    assert_that(whole.disagreements).is_empty()


def test_a_later_rerun_does_not_stretch_the_time() -> None:
    """The hours between two attempts are not time the tests took."""
    again = timed("3", "2026-12-30T05:00:00Z")
    again = replace(again, run=replace(again.run, attempt=2))
    parts = [
        timed("1", "2026-12-30T01:00:05Z"),
        timed("2", "2026-12-30T01:00:00Z"),
        again,
    ]
    timing = shards(parts).timing
    assert_that(timing.duration_ms).is_none()
    assert_that(timing.started).is_equal_to("2026-12-30T01:00:00Z")


def test_shards_of_a_coverage_job_and_without_a_run() -> None:
    """Jobs without tests stay such, and a run is not needed."""
    none = sample.without_counts("not-a-test-job", None)
    figure = sample.coverage(lines=measured.Metric(covered=1, total=2))
    whole = shards(
        [replace(shard(name, none, coverage=figure), run=None) for name in THREE]
    )
    assert_that(whole.tests.state).is_equal_to(declare.TestsState.NOT_A_TEST_JOB)
    assert_that(whole.run).is_none()


def test_a_rerun_replaces_the_earlier_attempt() -> None:
    """Only the job that ran again changes, whatever arrives first."""
    failed = shard("2", sample.failing("t"))
    again = shard("2", sample.counted(9), attempt=2)
    for order in permutations([shard("1"), failed, shard("3"), again]):
        whole = shards(order)
        assert_that(whole.tests.counts.failed).is_equal_to(0)
        assert_that(whole.tests.counts.passed).is_equal_to(15)
        assert_that(whole.run.attempt).is_equal_to(2)


def test_matrix_jobs_stay_separate_in_the_expected_order() -> None:
    """Nothing is added, and a job that did not report is listed."""
    names = ("3.9", "3.10", "3.11")
    jobs = collect([sample.leg("3.11", names), sample.leg("3.9", names)])
    assert_that([d.leg.leg_id for d in jobs.records]).is_equal_to(["3.9", "3.11"])
    assert_that(jobs.missing).is_equal_to(("3.10",))
    with pytest.raises(merge.MergeError, match="matrix jobs stay separate"):
        shards(jobs.records)


def test_a_failure_is_joined_only_when_id_and_message_are_equal() -> None:
    """The same test with another message is another failure."""
    parts = [
        sample.leg("1", THREE, sample.failing("a", "b")),
        sample.leg("2", THREE, sample.failing("a", "b", message="bang")),
        sample.leg("3", THREE, sample.failing("b", "a")),
    ]
    joined = merge.joined(collect(parts).records)
    found = {(one.test.id, one.test.message): one.legs for one in joined}
    assert_that(found).is_equal_to(
        {
            ("a", "boom"): ("1", "3"),
            ("b", "boom"): ("1", "3"),
            ("a", "bang"): ("2",),
            ("b", "bang"): ("2",),
        }
    )
    assert_that(merge.joined(parts, "flaky")).is_empty()
    assert_that(merge.joined(parts, "errors")).is_empty()


def test_a_cut_message_and_a_repeated_test_are_not_joined() -> None:
    """What cannot be compared, or happened twice in one job, stays separate."""
    cut = tested.Test(id="a", message="boo", cut=("message",))
    named = tested.Named(tests=(cut,), omitted=0)
    tests = replace(sample.counted(1, 1), failed=named)
    parts = [sample.leg(name, THREE, tests) for name in ("1", "2")]
    assert_that(merge.joined(parts)).is_length(2)
    twice = [sample.leg("1", THREE, sample.failing("a", "a"))]
    assert_that(merge.joined(twice)).is_length(2)


def other_run(record: Any) -> Any:
    """Return the record as one of another run."""
    return replace(record, run=replace(record.run, id=8))


def other_commit(record: Any) -> Any:
    """Return the record as one of another commit."""
    return replace(record, run=replace(record.run, head_commit="f" * 40))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (other_run, "differ in run.id"),
        (other_commit, "differ in run.head_commit"),
        (lambda d: replace(d, leg=None), "without a leg"),
        (lambda d: replace(d, tool=measured.Tool(name="x")), "different tools"),
        (lambda d: sample.leg("2", ("2", "3"), group="shards"), "of one group, got 2"),
        (lambda d: shard("1", sample.counted(4)), "two different records for '1'"),
    ],
)
def test_documents_that_do_not_belong_together_are_refused(
    change: Callable[[Any], Any], message: str
) -> None:
    """The error says what differs."""
    with pytest.raises(merge.MergeError, match=message):
        shards([shard("1"), change(shard("2"))])


def test_no_documents_are_refused() -> None:
    """An empty merge has no result."""
    with pytest.raises(merge.MergeError, match="got 0"):
        collect([])


def test_the_same_document_twice_is_one() -> None:
    """A file that is downloaded twice is not counted twice."""
    whole = shards([shard("1"), shard("1"), shard("2"), shard("3")])
    assert_that(whole.tests.counts.passed).is_equal_to(9)


def test_merged_shards_take_the_name_of_their_group() -> None:
    """The result can then stand for itself in a matrix."""
    parts = [
        replace(shard(name), leg=replace(shard(name).leg, group_name="chromium"))
        for name in THREE
    ]
    assert_that(shards(parts).leg).is_equal_to(model.Leg(leg_id="chromium"))


def test_tests_with_another_reason_are_not_joined() -> None:
    """Two jobs may skip one test for different reasons, and both are named."""

    def skipping(reason: str, *cut: str) -> Any:
        """Return tests of which one was skipped."""
        one = tested.Test(id="a", reason=reason, cut=cut)
        return replace(
            sample.counted(1, 0, 1), skipped=tested.Named(tests=(one,), omitted=0)
        )

    def legs(*tests: Any) -> list[tuple[str, ...]]:
        """Return which jobs are named together."""
        parts = [sample.leg(str(i), THREE, one) for i, one in enumerate(tests, 1)]
        return [one.legs for one in merge.joined(parts, "skipped")]

    assert_that(legs(skipping("no net"), skipping("no gpu"))).is_length(2)
    assert_that(legs(skipping("no net"), skipping("no net"))).is_equal_to([("1", "2")])
    cut = skipping("no net", "reason")
    assert_that(legs(cut, cut)).is_length(2)


def test_counts_over_the_limit_are_refused() -> None:
    """A sum no reader would accept is an error here, not later."""
    huge = sample.counted(declare.MAX_COUNT)
    with pytest.raises(merge.MergeError, match="passed: must be from 0 to"):
        shards([shard("1", huge), shard("2"), shard("3")])


def test_an_exit_code_outlives_a_missing_shard() -> None:
    """The failure of a shard that did report is known."""
    assert_that(shards([shard("1", exit_code=2)]).exit_code).is_equal_to(2)
    assert_that(shards([shard("1", exit_code=0)]).exit_code).is_none()


def test_a_threshold_of_the_merging_job_is_kept() -> None:
    """The caller may judge only the merged figure."""
    merged = sample.coverage("60", lines=measured.Metric(covered=1, total=2))
    figure = sample.coverage(lines=measured.Metric(covered=1, total=2))
    parts = [shard(name, coverage=figure) for name in THREE]
    whole = shards(parts, coverage=merged).coverage
    assert_that(whole.thresholds[0].verdict).is_equal_to(declare.Verdict.MISSED)


def test_a_thousand_skipped_tests_are_named() -> None:
    """The rest is counted; other lists stay at fifty."""

    def skipping(count: int) -> Any:
        """Return tests of which many were skipped."""
        tests = tuple(
            tested.Test(id=f"t{index}", reason="no") for index in range(count)
        )
        named = tested.Named(tests=tests, omitted=0)
        return replace(sample.counted(1, 0, count), skipped=named)

    whole = shards([shard(name, skipping(413)) for name in THREE])
    assert_that(whole.tests.skipped.tests).is_length(1000)
    assert_that(whole.tests.skipped.omitted).is_equal_to(239)
    with pytest.raises(ValueError, match="skipped: more than 1000 are named"):
        skipping(1001)


def two(name: str, tests: Any, **more: Any) -> Any:
    """Return one of two shards."""
    return sample.leg(name, ("1", "2"), tests, group="shards", **more)


@pytest.mark.parametrize("about", ["thresholds", "more", "on_empty", "flaky"])
def test_shards_with_other_choices_are_refused(about: str) -> None:
    """The caller gives every shard the same, so a difference is a mistake."""
    lines = declare.MetricName.LINES
    branches = declare.MetricName.BRANCHES
    figure = sample.coverage(lines=measured.Metric(covered=1, total=2))
    tests = sample.counted(1, flaky=0)
    plain = two("1", tests, coverage=figure.judged({lines: "80"}))
    other = {
        "thresholds": {"coverage": figure},
        "more": {"coverage": figure.judged({lines: "80", branches: "70"})},
        "on_empty": {
            "coverage": replace(figure, on_empty=declare.OnEmpty.FAIL).judged(
                {lines: "80"}
            )
        },
        "flaky": {"tests": sample.flaky_rule(tests, "pass")},
    }[about]
    with pytest.raises(merge.MergeError, match="the shards differ in"):
        shards([plain, replace(replace(plain, leg=two("2", tests).leg), **other)])


def test_only_the_latest_shards_must_agree_on_the_tested_commit() -> None:
    """A missing commit cannot hide a conflict between two known commits."""
    first, second = shard("1"), shard("2")
    old = replace(first, run=replace(first.run, tested_commit="a" * 40))
    current = replace(second, run=replace(second.run, tested_commit="b" * 40))
    with pytest.raises(merge.MergeError, match="tested_commit"):
        shards([old, shard("3"), current])
    retry = replace(first, run=replace(current.run, attempt=2))
    assert_that(shards([old, retry, current]).run.tested_commit).is_equal_to("b" * 40)
    assert_that(shards([retry, current, shard("3")]).run.tested_commit).is_none()


def test_a_shard_that_cannot_report_retries_keeps_known_failures_and_retries() -> None:
    """A lower bound can already fail the rule, even without the last shard."""
    names = tested.Named(tests=(tested.Test(id="twice", attempts=2),), omitted=0)
    known = replace(sample.counted(1, flaky=1), flaky=names)
    silent = replace(sample.counted(2), unreported=(declare.Unreported.FLAKY,))
    parts = [
        shard("1", sample.flaky_rule(known, "fail")),
        shard("2", sample.flaky_rule(silent, "fail")),
    ]
    for last in ([], [shard("3", sample.flaky_rule(known, "fail"))]):
        whole = shards(parts + last)
        count = 1 + len(last)
        assert_that(whole.tests.flaky_tests.verdict).is_equal_to(declare.Verdict.MISSED)
        assert_that(whole.tests.flaky.tests).is_equal_to(names.tests * count)
        assert_that(whole.tests.counts.total).is_equal_to(2 + 2 * count)
        text = render.render(view.line_up([whole]))
        assert_that(text.lower()).contains(
            f"at least {count} test", f"on a retry (at least {count})"
        )
        assert_that(text).contains("twice", "🧮 Counted", f"| at least {count} |")
        assert_that(text).contains("which other tests needed a retry")
    failed = shards([shard("1", sample.failing("broken"))])
    text = render.render(view.line_up([failed]))
    assert_that(text).contains(
        "At least 1 test failed", "Failed tests (at least 1)", "broken"
    )


def test_a_contradictory_plan_needs_a_partial_result() -> None:
    """A record read from disk has to obey the same rule as the TAP stream."""
    plan = tested.Plan(planned=2, reported=1)
    tests = replace(
        sample.counted(1),
        plan=plan,
        state=declare.TestsState.PARTIAL,
        reason="one missing",
    )
    record = codec.plain(sample.record(tests))
    assert_that(codec.build(record).tests).is_equal_to(tests)
    record["tests"]["state"] = "counted"
    with pytest.raises(codec.RecordError, match="plan"):
        codec.build(record)
