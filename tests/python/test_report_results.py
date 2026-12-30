# SPDX-License-Identifier: MIT
"""The result of a run: every combination of facts has one true sentence (#2123)."""

from __future__ import annotations

from dataclasses import replace
from itertools import product
from pathlib import Path
from typing import Any

import pytest
import report_build as sample
from assertpy import assert_that
from report import declare, generate, model, results, table, tested
from report.table import Box, Fact, Job
from report_states import COVERAGE, ERROR, GREEN, RED, TESTS, UNMET, made

# What a reader must learn about the coverage, whatever else happened.
SAID = {
    "met": "threshold met",
    "missed": "line coverage 50.00% is below the threshold of 50.001%",
    "unjudged": "line coverage was not measured (threshold 50%)",
    "unreadable": "the coverage report could not be read",
    "unreadable-judged": "the coverage report could not be read",
    "missing": "there is no coverage report",
    "missing-judged": "there is no coverage report",
    "nothing": "there was no code to measure",
    "nothing-judged": "there was no code to measure",
    "nothing-skipped": "the coverage threshold was skipped, as configured",
}
JOBS = (None, *Job)


def decided(
    tests: str, coverage: str = "off", job: Job | None = None, **more: Any
) -> Any:
    """Return the result of one job."""
    fact = Fact(record=made(tests, coverage, **more), job=job)
    return results.decide([fact])


@pytest.mark.parametrize("tests", TESTS)
def test_every_combination_has_a_true_sentence(tests: str) -> None:
    """Green needs a reason, no gap is hidden, and GitHub is never contradicted."""
    for coverage, job, code in product(COVERAGE, JOBS, (None, 0, 3)):
        if made(tests, coverage) is None:
            continue
        result = decided(tests, coverage, job, exit_code=code)
        text, box = result.headline, result.box
        case = f"{tests}, {coverage}, {job}, {code}: {result}"
        for wrong in ("{", "None", "n/a", "  ", "· ·"):
            assert_that(text).described_as(case).does_not_contain(wrong)
        if coverage in SAID:
            assert_that(text.lower()).described_as(case).contains(SAID[coverage])
        if tests in RED:
            green = job in (Job.SUCCESS, Job.SKIPPED)
            wanted = Box.ATTENTION if green else Box.FAILED
            assert_that(box).described_as(case).is_equal_to(wanted)
        elif job in (Job.SKIPPED, Job.CANCELLED, Job.TIMED_OUT):
            assert_that(box).described_as(case).is_in(Box.NOTE, Box.ATTENTION)
        if box is Box.PASSED:
            assert_that(job in (None, Job.SUCCESS)).described_as(case).is_true()
            assert_that(bool(code)).described_as(case).is_false()
            gap = coverage in (*UNMET, "missing", "unreadable")
            assert_that(gap).described_as(case).is_false()
            fine = tests in GREEN or (tests, coverage) == ("not-a-test-job", "met")
            assert_that(fine).described_as(case).is_true()
        if job is Job.SUCCESS:
            assert_that(box).described_as(case).is_not_equal_to(Box.FAILED)
        if job is Job.FAILURE:
            assert_that(box).described_as(case).is_in(Box.FAILED, Box.ATTENTION)
            if box is Box.ATTENTION:
                assert_that(text).described_as(case).contains(
                    "GitHub shows the job as failed"
                )
        if "flaky" in tests:
            assert_that(text).described_as(case).contains("7 tests passed")


def test_every_row_of_the_table_is_reached() -> None:
    """No row is hidden behind an earlier one."""
    step = model.FailedStep(name="Install")
    reached = {decided("missing", failed_step=step).state}
    for tests, coverage, job in product(TESTS, COVERAGE, JOBS):
        reached.add(decided(tests, coverage, job).state)
    assert_that(reached).is_equal_to({row.state for row in table.ROWS})


@pytest.mark.parametrize(
    ("facts", "state", "box", "headline"),
    [
        (("passed",), "passed", "passed", "All tests passed"),
        (
            ("failed", "met", Job.FAILURE),
            "failed",
            "failed",
            "5 tests failed · coverage threshold met",
        ),
        (
            ("flaky-allowed", "met", Job.SUCCESS),
            "passed",
            "passed",
            "All tests passed · 7 tests passed on a retry, "
            "which does not count as a failure here · coverage threshold met",
        ),
        (
            ("flaky-blocks", "off", Job.FAILURE),
            "flaky-blocks",
            "failed",
            "7 tests passed only on a retry, which counts as a failure here",
        ),
        (
            ("failed-and-flaky", "off", Job.FAILURE),
            "failed",
            "failed",
            "5 tests failed · 7 tests passed on a retry, "
            "which counts as a failure here",
        ),
        (
            ("retries-unknown",),
            "passed",
            "passed",
            "All tests passed · "
            "sample does not report retries, "
            "so flaky tests cannot be detected here",
        ),
        (
            ("failed", "off", Job.SUCCESS),
            "failed",
            "attention",
            "5 tests failed · GitHub shows the job as passed",
        ),
        (
            ("passed", "missed", Job.FAILURE),
            "below-threshold",
            "failed",
            "All tests passed, but line coverage 50.00% is below the threshold "
            "of 50.001%",
        ),
        (
            ("not-a-test-job", "unjudged"),
            "below-threshold",
            "failed",
            "Line coverage was not measured (threshold 50%)",
        ),
        (
            ("passed", "missing", Job.SUCCESS),
            "coverage-missing",
            "attention",
            "All tests passed, but there is no coverage report",
        ),
        (
            ("passed", "nothing-skipped", Job.SUCCESS),
            "passed",
            "passed",
            "All tests passed · there was no code to measure · "
            "the coverage threshold was skipped, as configured",
        ),
        (
            ("not-a-test-job", "nothing"),
            "nothing-to-measure",
            "attention",
            "There was no code to measure",
        ),
        (
            ("not-a-test-job", "measured"),
            "coverage-only",
            "note",
            "Coverage measured; this job runs no tests",
        ),
        (
            ("only-expected",),
            "none-passed",
            "attention",
            "No test passed: 17 expected failures",
        ),
        (
            ("mixed",),
            "passed",
            "passed",
            "All tests passed · 17 expected failures · "
            "13 tests expected to fail passed",
        ),
        (
            ("interrupted", "missing", Job.SUCCESS),
            "coverage-missing",
            "attention",
            "No test failed, but there is no coverage report · "
            "19 with another outcome",
        ),
        (
            ("all-skipped", "missing"),
            "coverage-missing",
            "attention",
            "No test passed (11 skipped), and there is no coverage report",
        ),
        (
            ("failed", "off", Job.SKIPPED),
            "failed",
            "attention",
            "5 tests failed · GitHub shows the job as skipped",
        ),
        (
            ("partial", "missed"),
            "below-threshold",
            "failed",
            "The results are incomplete, and line coverage 50.00% is below the "
            "threshold of 50.001%",
        ),
        (
            ("unreadable", "off", Job.FAILURE),
            "unreadable",
            "attention",
            "The test report could not be read · GitHub shows the job as failed",
        ),
        (
            ("missing", "off", Job.FAILURE),
            "no-report",
            "attention",
            "There is no test report · GitHub shows the job as failed",
        ),
        (
            ("partial-failed", "off", Job.TIMED_OUT),
            "failed",
            "failed",
            "5 tests failed · GitHub shows the job as timed out · "
            "the results are incomplete",
        ),
        (
            ("passed", "off", Job.FAILURE),
            "job-failed",
            "failed",
            "All tests passed, but the job failed",
        ),
    ],
)
def test_the_words_of_common_results(
    facts: tuple[Any, ...], state: str, box: str, headline: str
) -> None:
    """The sentences readers see most."""
    result = decided(*facts)
    assert_that((result.state, str(result.box), result.headline)).is_equal_to(
        (state, box, headline)
    )


INSTALL = model.FailedStep(
    name="Install dependencies", exit_code=1, phase=declare.Phase.BEFORE_TESTS
)
INSIDE = model.FailedStep(name="Test", phase=declare.Phase.TESTS)
LINT = model.FailedStep(name="Lint", exit_code=2, phase=declare.Phase.AFTER_TESTS)
# A name with the headline's own words: it is never rewritten.
RETRY = model.FailedStep(
    name="Retry failed tests in the step", exit_code=1, phase=declare.Phase.TESTS
)


@pytest.mark.parametrize(
    ("tests", "job", "more", "headline"),
    [
        (
            "missing",
            Job.FAILURE,
            {"failed_step": INSTALL},
            "The run did not finish · no test ran",
        ),
        (
            "missing",
            None,
            {"failed_step": INSIDE},
            "The run did not finish",
        ),
        (
            "passed",
            Job.FAILURE,
            {"failed_step": RETRY},
            "All tests passed, but the step “Retry failed tests in the step” "
            "failed with exit code 1",
        ),
        (
            "missing",
            Job.FAILURE,
            {"failed_step": RETRY},
            "The run did not finish",
        ),
        (
            "missing",
            Job.FAILURE,
            {"exit_code": 137},
            "There is no test report · GitHub shows the job as failed · "
            "sample ended with exit code 137",
        ),
        (
            "passed",
            Job.FAILURE,
            {"failed_step": LINT},
            "All tests passed, but the step “Lint” failed with exit code 2",
        ),
        (
            "passed",
            Job.SUCCESS,
            {"exit_code": 3},
            "All tests passed, but sample ended with exit code 3 · "
            "GitHub shows the job as passed",
        ),
        (
            "missing",
            Job.SUCCESS,
            {"failed_step": INSIDE},
            "The run did not finish · GitHub shows the job as passed",
        ),
        (
            "flaky-allowed",
            Job.FAILURE,
            {"exit_code": 1},
            "All tests passed, but sample ended with exit code 1 · 7 tests passed on "
            "a retry, which does not count as a failure here, but sample itself may "
            "fail on it",
        ),
        (
            "failed",
            None,
            {"failed_step": model.FailedStep(name="Lint")},
            "5 tests failed · the step “Lint” failed",
        ),
    ],
)
def test_what_stopped_a_run_is_named_as_far_as_it_is_known(
    tests: str, job: Job | None, more: dict[str, Any], headline: str
) -> None:
    """A run is unfinished only when the record says so."""
    assert_that(decided(tests, job=job, **more).headline).is_equal_to(headline)


def test_a_job_without_a_record_still_has_a_result() -> None:
    """Only what GitHub says is known then."""
    states = {job: results.decide([Fact()], overall=job).state for job in (None, *Job)}
    assert_that(states).is_equal_to(
        {
            None: "no-report",
            Job.SUCCESS: "no-report",
            Job.FAILURE: "no-report",
            Job.CANCELLED: "cancelled",
            Job.SKIPPED: "skipped",
            Job.TIMED_OUT: "timed-out",
        }
    )


def several(*names: str, overall: Job | None = None, key: str | None = None) -> Any:
    """Return the result of jobs named "tests+coverage"; "-" did not report."""
    facts = []
    for index, name in enumerate(names):
        tests, _, coverage = name.partition("+")
        leg = model.Leg(leg_id=str(index), key=key)
        record = None if name == "-" else made(tests, coverage or "off", leg=leg)
        facts.append(Fact(record=record))
    return results.decide(facts, overall=overall)


@pytest.mark.parametrize(
    ("names", "overall", "state", "box", "headline"),
    [
        (
            ("passed", "passed"),
            None,
            "passed",
            "passed",
            "Tests passed in both jobs",
        ),
        (
            ("passed", "failed", "-"),
            Job.FAILURE,
            "failed",
            "failed",
            "Tests failed in 1 of 3 jobs · No test report in 1 of 3 jobs",
        ),
        (
            ("passed", "-"),
            Job.FAILURE,
            "no-report",
            "attention",
            "No test report in 1 of 2 jobs · GitHub shows at least one job as failed",
        ),
        (
            ("passed", "failed"),
            Job.SUCCESS,
            "failed",
            "attention",
            "Tests failed in 1 of 2 jobs, although GitHub shows that job as passed",
        ),
        (
            ("passed", "flaky"),
            Job.SUCCESS,
            "passed",
            "passed",
            "Tests passed in both jobs · tests passed on a retry in 1 of 2 jobs",
        ),
        (
            ("flaky-blocks", "passed"),
            Job.FAILURE,
            "flaky-blocks",
            "failed",
            "Blocked by flaky tests in 1 of 2 jobs",
        ),
        (
            ("failed+missed", "failed+unreadable", "partial-failed"),
            Job.FAILURE,
            "failed",
            "failed",
            "Failed in all 3 jobs · coverage threshold not met in 1 of 3 jobs · "
            "unreadable coverage report in 1 of 3 jobs · "
            "incomplete results in 1 of 3 jobs",
        ),
        (
            ("passed", "passed"),
            Job.FAILURE,
            "job-failed",
            "failed",
            "Tests passed in both jobs · GitHub shows at least one job as failed",
        ),
        (
            ("passed", "passed"),
            Job.CANCELLED,
            "cancelled",
            "attention",
            "Tests passed in both jobs · GitHub shows at least one job as cancelled",
        ),
        (("-", "-"), Job.SKIPPED, "skipped", "note", "Skipped in both jobs"),
        (("-", "-"), None, "no-report", "attention", "No test report in either job"),
        (
            ("-", "-", "-"),
            None,
            "no-report",
            "attention",
            "No test report in any of the 3 jobs",
        ),
    ],
)
def test_the_words_of_several_jobs(
    names: tuple[str, ...], overall: Job | None, state: str, box: str, headline: str
) -> None:
    """The strongest box wins, and nothing GitHub shows is left out."""
    result = several(*names, overall=overall)
    assert_that((result.state, str(result.box), result.headline)).is_equal_to(
        (state, box, headline)
    )


def test_a_job_known_to_have_failed_is_counted() -> None:
    """When single jobs are known, the headline says how many."""
    facts = [Fact(record=made("unreadable"), job=Job.FAILURE), Fact(made("passed"))]
    assert_that(results.decide(facts, overall=Job.FAILURE).headline).is_equal_to(
        "Unreadable test report in 1 of 2 jobs, and GitHub shows that job as failed"
    )


def test_github_is_counted_within_each_result() -> None:
    """A headline says which of the jobs it speaks of."""
    record = made("failed")
    jobs = (Job.SUCCESS, Job.FAILURE, Job.CANCELLED, Job.TIMED_OUT)
    facts = [Fact(record=record, job=job) for job in jobs]
    assert_that(results.decide(facts).headline).is_equal_to(
        "Failed in all 4 jobs, although GitHub shows 1 of them as passed, "
        "and GitHub shows 1 of them as cancelled, "
        "and GitHub shows 1 of them as timed out"
    )
    facts = [Fact(job=Job.FAILURE), Fact(record=made("unreadable"), job=Job.FAILURE)]
    assert_that(results.decide(facts, overall=Job.FAILURE).headline).is_equal_to(
        "Unreadable test report in 1 of 2 jobs, and GitHub shows that job as failed · "
        "No test report in 1 of 2 jobs, and GitHub shows that job as failed"
    )


def test_the_name_of_a_tool_is_never_changed() -> None:
    """A sentence may begin with it, in the tool's own letters."""
    record = sample.record(
        TESTS["not-a-test-job"],
        coverage=COVERAGE["measured"],
        tool=sample.measured.Tool(name="coverage.py"),
        exit_code=2,
    )
    headline = results.decide([Fact(record=record)]).headline
    assert_that(headline).is_equal_to("coverage.py ended with exit code 2")


def test_the_choice_for_flaky_tests_is_said_among_several_jobs() -> None:
    """The report says which choice applied, however many jobs there are."""
    assert_that(several("flaky-allowed", "passed", "passed").headline).is_equal_to(
        "Tests passed in all 3 jobs · tests passed on a retry in 1 of 3 jobs, "
        "which does not count as a failure here"
    )


@pytest.mark.parametrize(
    ("key", "place"),
    [
        ("python-version", "on both versions"),
        ("rust-toolchain", "on both toolchains"),
        ("os", "on both systems"),
        ("BROWSER", "on both browsers"),
        ("shard", "in both jobs"),
        (None, "in both jobs"),
    ],
)
def test_the_jobs_are_called_by_the_callers_matrix_key(
    key: str | None, place: str
) -> None:
    """A version is a version; anything unknown is a job."""
    headline = several("passed", "passed", key=key).headline
    assert_that(headline).is_equal_to(f"Tests passed {place}")


def failing_everywhere(*tests: Any) -> str:
    """Return the headline when each of the tests ran on one Python version."""
    leg = model.Leg(leg_id="3.13", key="python-version")
    facts = [Fact(record=sample.record(one, leg=leg)) for one in tests]
    return str(results.decide(facts, overall=Job.FAILURE).headline)


def test_the_same_failures_everywhere_are_said_once() -> None:
    """The approved words, and only when every job names exactly these tests."""
    same = [sample.failing("a", "b"), sample.failing("b", "a", message="other")]
    assert_that(failing_everywhere(*same)).is_equal_to(
        "Failed on both versions · the same 2 tests everywhere"
    )
    one = sample.failing("a")
    assert_that(failing_everywhere(*[one] * 5)).is_equal_to(
        "Failed on all 5 versions · the same test everywhere"
    )
    cut = tested.Named(tests=(tested.Test(id="a", cut=("id",)),), omitted=0)
    more = tested.Named(tests=(tested.Test(id="a"),), omitted=1)
    unclear = (
        sample.failing("c"),
        sample.counted(1, 1),
        replace(one, failed=cut),
        replace(sample.counted(1, 2), failed=more),
        replace(one, errors=ERROR),
    )
    for other in unclear:
        assert_that(failing_everywhere(one, other)).does_not_contain("same")


def test_several_jobs_are_green_only_when_each_one_may_be() -> None:
    """One job that is not green keeps the whole run from being green."""
    names = [name for name in TESTS if name != "not-a-test-job"]
    for pair in product([*names, "not-a-test-job+met"], repeat=2):
        boxes = {several(name).box for name in pair}
        green = several(*pair).box is Box.PASSED
        assert_that(green).described_as(str(pair)).is_equal_to(boxes == {Box.PASSED})


def test_no_facts_are_an_error() -> None:
    """Nothing to report is a mistake of the caller, not a green run."""
    with pytest.raises(ValueError, match="one fact per expected job"):
        results.decide([])


def test_the_table_on_the_page_is_generated(tmp_path: Path) -> None:
    """Every row is shown with the colour of its box; markers are needed."""
    files = {generate.PAGE: generate.FILES[generate.PAGE]}
    page = tmp_path / generate.PAGE
    page.parent.mkdir(parents=True)
    page.write_text(f"before\n{generate.START}\n{generate.END}\nafter\n", "utf-8")
    assert_that(generate.main([], tmp_path, files)).is_equal_to(0)
    text = page.read_text("utf-8")
    assert_that(text).starts_with("before\n").ends_with("after\n")
    for row in table.ROWS:
        assert_that(text).contains(f"| `{row.state}`")
    assert_that(text).contains("| failed (red) ").contains("| note (blue) ")
    assert_that(generate.main(["--check"], tmp_path, files)).is_equal_to(0)
    page.write_text("no markers", "utf-8")
    with pytest.raises(ValueError, match="markers of the result table are missing"):
        generate.main([], tmp_path, files)
