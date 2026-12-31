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
from report.table import Fact, Job
from report_states import COVERAGE, ERROR, TESTS, made

JOBS = (None, *Job)


def decided(
    tests: str, coverage: str = "off", job: Job | None = None, **more: Any
) -> Any:
    """Return the result of one job."""
    fact = Fact(record=made(tests, coverage, **more), job=job)
    return results.decide([fact])


def test_every_row_of_the_table_is_reached() -> None:
    """No row is hidden behind an earlier one."""
    reached = {decided("missing", failed_step=INSTALL).state}
    for tests, coverage, job in product(TESTS, COVERAGE, JOBS):
        reached.add(decided(tests, coverage, job).state)
    assert_that(reached).is_equal_to({row.state for row in table.ROWS} - {""})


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
            "of 50.00…%",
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
            "threshold of 50.00…%",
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
            "At least 5 tests failed · GitHub shows the job as timed out · "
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
            "There is no test report · the step “Test” failed",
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
            "There is no test report · GitHub shows the job as failed · the step "
            "“Retry failed tests in the step” failed with exit code 1",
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
            "There is no test report · the step “Test” failed",
        ),
        (
            "flaky-allowed",
            Job.FAILURE,
            {"exit_code": 1},
            "All tests passed, but sample ended with exit code 1 · 7 tests passed on "
            "a retry, which does not count as a failure here, but sample itself may "
            "fail on them",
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
    """A run is unfinished only when a step before the tests failed."""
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
            "Failed in all 3 jobs · Coverage threshold not met in 1 of 3 jobs · "
            "Incomplete results in 1 of 3 jobs · "
            "Unreadable coverage report in 1 of 3 jobs",
        ),
        (
            ("passed", "passed"),
            Job.FAILURE,
            "job-failed",
            "failed",
            "GitHub shows at least one job as failed · Tests passed in both jobs",
        ),
        (
            ("passed", "passed"),
            Job.CANCELLED,
            "cancelled",
            "attention",
            "GitHub shows at least one job as cancelled · Tests passed in both jobs",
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
        "Failed in all 4 jobs, although GitHub shows 1 of them as passed · "
        "Cancelled in 1 of 4 jobs · Ran out of time in 1 of 4 jobs"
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
    same = [sample.failing("a", "b"), sample.failing("b", "a")]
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
        # The list below the headline has two entries then.
        sample.failing("a", message="other"),
        sample.counted(1, 1),
        replace(one, failed=cut),
        replace(sample.counted(1, 2), failed=more),
        replace(one, errors=ERROR),
    )
    for other in unclear:
        assert_that(failing_everywhere(one, other)).does_not_contain("same")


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
        assert_that(text).contains(f"| `{row.state}`" if row.state else row.when)
    assert_that(text).contains("| failed (red) ").contains("| note (blue) ")
    assert_that(generate.main(["--check"], tmp_path, files)).is_equal_to(0)
    page.write_text("no markers", "utf-8")
    with pytest.raises(ValueError, match="markers of a table are missing"):
        generate.main([], tmp_path, files)


@pytest.mark.parametrize(
    ("facts", "overall", "box", "headline"),
    [
        (
            [("passed", "off", Job.SUCCESS), ("passed", "missed", Job.SKIPPED)],
            None,
            "attention",
            "Coverage threshold not met in 1 of 2 jobs · Skipped in 1 of 2 jobs",
        ),
        (
            [("unreadable", "off", Job.SKIPPED), ("passed", "off", None)],
            None,
            "attention",
            "Unreadable test report in 1 of 2 jobs · Skipped in 1 of 2 jobs",
        ),
        (
            [("failed", "missed", None), ("passed", "missed", None)],
            None,
            "failed",
            "Tests failed in 1 of 2 jobs · Coverage threshold not met in both jobs",
        ),
        (
            [("passed", "off", None), ("none-found", "off", None)],
            Job.FAILURE,
            "failed",
            "GitHub shows at least one job as failed · No tests found in 1 of 2 jobs",
        ),
        (
            [("missing", "missed", Job.FAILURE)],
            None,
            "failed",
            "Line coverage 50.00% is below the threshold of 50.00…% · "
            "there is no test report",
        ),
        (
            [("only-expected", "missing", None)],
            None,
            "attention",
            "No test passed (17 expected failures), and there is no coverage report",
        ),
    ],
)
def test_combinations_reviewers_found(
    facts: list[Any], overall: Job | None, box: str, headline: str
) -> None:
    """The laws cover them; here a reader sees the sentences."""
    known = [Fact(record=made(one, two), job=job) for one, two, job in facts]
    result = results.decide(known, overall=overall)
    assert_that((str(result.box), result.headline)).is_equal_to((box, headline))


@pytest.mark.parametrize(
    ("names", "code", "job", "box", "headline"),
    [
        (
            ("passed", "off"),
            130,
            Job.CANCELLED,
            "attention",
            "The job was cancelled before it finished · "
            "sample ended with exit code 130",
        ),
        (
            ("partial", "unjudged"),
            137,
            Job.TIMED_OUT,
            "attention",
            "The job ran out of time · the results are incomplete · "
            "line coverage was not measured (threshold 50%) · "
            "sample ended with exit code 137",
        ),
        (
            ("failed", "off"),
            143,
            Job.CANCELLED,
            "failed",
            "5 tests failed · GitHub shows the job as cancelled",
        ),
        (
            ("passed", "missed"),
            130,
            Job.CANCELLED,
            "failed",
            "All tests passed, but line coverage 50.00% is below the threshold of "
            "50.00…% · GitHub shows the job as cancelled · "
            "sample ended with exit code 130",
        ),
    ],
)
def test_a_stopped_job_explains_its_exit_code(
    names: tuple[str, str], code: int, job: Job, box: str, headline: str
) -> None:
    """A push that replaces a run does not make it red; what was judged stays."""
    result = results.decide([Fact(record=made(*names, exit_code=code), job=job)])
    assert_that((str(result.box), result.headline)).is_equal_to((box, headline))


def test_one_word_for_all_jobs_explains_an_exit_code_too() -> None:
    """The job with the exit code may be the cancelled one."""
    facts = [Fact(record=made("passed", exit_code=130)), Fact(record=made("passed"))]
    result = results.decide(facts, overall=Job.CANCELLED)
    assert_that((str(result.box), result.headline)).is_equal_to(
        (
            "attention",
            "GitHub shows at least one job as cancelled · Tests passed in both jobs",
        )
    )


def test_a_skipped_job_says_what_its_record_holds() -> None:
    """The box stays blue, and the good result stands beside it."""
    record = made("passed", "met")
    alone = results.decide([Fact(record=record, job=Job.SKIPPED)])
    assert_that((str(alone.box), alone.headline)).is_equal_to(
        ("note", "The job was skipped · all tests passed · coverage threshold met")
    )
    both = results.decide([Fact(record=record)] * 2, overall=Job.SKIPPED)
    assert_that((str(both.box), both.headline)).is_equal_to(
        ("note", "Skipped in both jobs · Tests passed in both jobs")
    )


def test_all_jobs_github_shows_so_are_counted() -> None:
    """Also one whose own failure explains it already."""
    names = (("passed", "unreadable"), ("failed", "unreadable"))
    facts = [Fact(record=made(*pair), job=Job.FAILURE) for pair in names]
    assert_that(results.decide(facts).headline).is_equal_to(
        "Tests failed in 1 of 2 jobs · Unreadable coverage report in both jobs, "
        "and GitHub shows them as failed"
    )


def test_a_failure_explains_the_exit_code_in_every_state() -> None:
    """One failure is not said twice."""
    for tests, words in (
        ("partial-failed", "At least 5 tests failed · the results are incomplete"),
        ("error", "1 error outside a test"),
    ):
        result = results.decide([Fact(record=made(tests, exit_code=2))])
        assert_that(result.headline).is_equal_to(words)


def test_a_run_that_broke_off_explains_what_never_came() -> None:
    """The approved words stay when coverage and a threshold were asked for."""
    record = made("missing", "missing-judged", failed_step=INSTALL, exit_code=None)
    result = results.decide([Fact(record=record, job=Job.FAILURE)])
    assert_that((str(result.box), result.headline)).is_equal_to(
        ("attention", "The run did not finish · no test ran")
    )


@pytest.mark.parametrize(
    ("tests", "coverage", "job", "words", "whole"),
    [
        ("passed", "off", None, "Passed", True),
        ("passed", "met", Job.SUCCESS, "Passed", True),
        ("flaky-allowed", "off", None, "Passed · 7 on a retry", True),
        ("interrupted", "off", None, "No test failed · 19 with another outcome", True),
        ("mixed", "off", None, "Passed · 17 expected failures", False),
        ("failed", "off", Job.FAILURE, "5 failed", True),
        ("failed", "off", Job.SUCCESS, "5 failed · GitHub: passed", True),
        ("failed", "missed", None, "5 failed · coverage too low", True),
        ("failed", "missed", Job.SUCCESS, "5 failed · GitHub: passed", False),
        ("error", "off", None, "1 error outside a test", True),
        ("passed", "missed", None, "Coverage too low", True),
        ("passed", "unjudged", None, "Coverage not measured", False),
        ("flaky-blocks", "off", None, "Flaky tests block", False),
        ("retries-unknown", "off", None, "Passed", False),
        ("passed", "off", Job.FAILURE, "Failed outside the tests", False),
        ("missing", "off", None, "No report", True),
        ("missing", "off", Job.FAILURE, "No report · GitHub: failed", True),
        ("partial", "off", None, "Results incomplete", True),
        ("passed", "off", Job.SKIPPED, "Skipped · passed", True),
        ("missing", "off", Job.CANCELLED, "Cancelled · no report", True),
        ("missing", "off", Job.TIMED_OUT, "Timed out · no report", True),
    ],
)
def test_the_few_words_of_a_row(
    tests: str, coverage: str, job: Job | None, words: str, whole: bool
) -> None:
    """At most two facts, the strongest first, and it is known when more is true."""
    fact = Fact(record=made(tests, coverage), job=job)
    assert_that(results.brief(fact)).is_equal_to(results.Brief(words, whole))


def test_a_job_that_did_not_finish_says_so_in_its_row() -> None:
    """The details name the step."""
    step = model.FailedStep(name="Install", phase=declare.Phase.BEFORE_TESTS)
    fact = Fact(record=made("missing", failed_step=step), job=Job.FAILURE)
    assert_that(results.brief(fact)).is_equal_to(results.Brief("Did not finish", False))
