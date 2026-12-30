# SPDX-License-Identifier: MIT
"""What is always true when facts of several jobs or shards meet (#2123).

These tests walk through every pair of states, verdicts, choices and job results
instead of naming cases: nothing gets better by joining, no number in a headline
differs from the facts, and every result GitHub shows is said or explained.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from itertools import product
from typing import Any

import pytest
import report_build as sample
from assertpy import assert_that
from report import codec, declare, measured, merge, results
from report.table import ROWS, STRENGTH, Box, Fact, Job
from report_states import COVERAGE, HALF, PARTS, TESTS, made, no_figure, part

STATE = declare.TestsState
JOBS = (None, *Job)
REDS = {row.state for row in ROWS if row.box is Box.FAILED}
WORDS = ("passed", "failed", "cancelled", "skipped", "timed out")
SHOWN = dict(zip(Job, WORDS, strict=True))
Judge = Callable[[Any, Any], bool]


def facts_of_tests() -> list[Any]:
    """Return every state of the tests with every job result."""
    records = [made(name) for name in TESTS if name != "not-a-test-job"]
    return [Fact(record=r, job=job) for r, job in product([None, *records], JOBS)]


def facts_of_coverage() -> list[Any]:
    """Return every state of the coverage with the results a gate can have."""
    names = product(("passed", "failed", "not-a-test-job"), COVERAGE)
    records = [record for record in (made(*pair) for pair in names) if record]
    jobs = (None, Job.SUCCESS, Job.FAILURE)
    return [Fact(record=record, job=job) for record, job in product(records, jobs)]


def counts(fact: Any) -> Any:
    """Return the counts of a job, zeros when it has none."""
    found = fact.record.tests.counts if fact.record else None
    return found or sample.tested.Counts(passed=0, failed=0, skipped=0)


def in_state(*states: str) -> Judge:
    """Return whether a job alone has one of the states."""
    return lambda fact, alone: alone.state in states


def covers(state: str, row: str) -> Judge:
    """Return whether the coverage is in a state its row does not say already."""
    return lambda fact, alone: (
        fact.record is not None
        and fact.record.coverage.state == state
        and alone.state != row
    )


def verdict(fact: Any, *wanted: str) -> bool:
    """Tell whether a threshold of the job has one of the verdicts."""
    found = fact.record.coverage.thresholds if fact.record else ()
    return any(str(item.verdict) in wanted for item in found)


# Which jobs a phrase of a headline speaks of, told from the facts alone.
PHRASES: dict[str, Judge] = {row.among: in_state(row.state) for row in ROWS} | {
    "Tests failed": lambda f, one: one.state == "failed" and counts(f).failed,
    "No test failed": in_state("passed"),
    "incomplete results": lambda f, one: (
        f.record is not None
        and f.record.tests.state is STATE.PARTIAL
        and one.state != "incomplete"
    ),
    "tests passed on a retry": lambda f, one: (
        bool(counts(f).flaky) and one.state != "flaky-blocks"
    ),
    "flaky tests cannot be detected": lambda f, one: (
        "does not report retries" in one.headline
    ),
    "tests expected to fail passed": lambda f, one: bool(counts(f).unexpected_passes),
    "tests with another outcome": lambda f, one: bool(counts(f).other),
    "coverage threshold not met": lambda f, one: (
        verdict(f, "missed", "not-measured") and one.state != "below-threshold"
    ),
    "coverage threshold skipped, as configured,": lambda f, one: (
        verdict(f, "skipped-by-choice")
    ),
    "unreadable coverage report": covers("unreadable", "coverage-unreadable"),
    "no coverage report": covers("missing", "coverage-missing"),
    "no code to measure": covers("nothing-to-measure", "nothing-to-measure"),
}
WHERE = re.compile(
    r"^(?P<what>.+?) (?:in|on) (?:(?P<both>both|either)|(?:all|any of the) (?P<all>\d+)"
    r"|(?P<some>\d+) of "
    r"(?P<of>\d+)) \w+(?P<rest>, .*)?$"
)
GITHUB = re.compile(r"GitHub shows (that job|them|\d+ of them) as ([a-z ]+?)(?:,|$)")


# In a matrix the choice is one for all jobs; here each may have its own.
CHOSE = {
    "": None,
    ", which does not count as a failure here": "pass",
    ", which counts as a failure here": "fail",
}


def chosen(fact: Any) -> str | None:
    """Return the caller's choice for flaky tests."""
    rule = fact.record.tests.flaky_tests if fact.record else None
    return str(rule.choice) if rule else None


def true_of(match: re.Match[str], fact: Any, alone: Any) -> bool:
    """Tell from the facts whether a part of a headline speaks of a job."""
    what = match["what"]
    if what == "tests passed on a retry" and CHOSE[match["rest"] or ""] != chosen(fact):
        return False
    return bool(PHRASES[what](fact, alone))


def states_of(what: str) -> set[str]:
    """Return the states a phrase stands for."""
    exact = {"Tests failed": {"failed"}, "No test failed": {"passed"}}
    return exact.get(what) or {row.state for row in ROWS if row.among == what}


def problems(facts: list[Any], result: Any, alone: list[Any]) -> list[str]:
    """Compare a headline for several jobs with what is true of each of them."""
    found, said, states = [], Counter[str](), set()
    for words in result.headline.split(" · "):
        if words.startswith(("the same ", "GitHub shows at least")):
            continue
        match = WHERE.match(words)
        if match is None or match["what"] not in PHRASES:
            found.append(f"unknown words: {words}")
            continue
        count = int(match["all"] or match["some"] or 2)
        true = sum(true_of(match, *pair) for pair in zip(facts, alone, strict=True))
        if count != true or int(match["of"] or count) != len(facts):
            found.append(f"{words}: true of {true} of {len(facts)}")
        states |= states_of(match["what"])
        for who, word in GITHUB.findall(match["rest"] or ""):
            said[word] += {"that job": 1, "them": count}.get(who) or int(who.split()[0])
    shows = r"GitHub shows the job as ([a-z]+(?: out)?)"
    want = Counter(w for one in alone for w in re.findall(shows, one.headline))
    if said != want:
        found.append(f"GitHub shows {dict(want)}, said {dict(said)}")
    hidden = {one.state for one in alone} - states
    if hidden - {"passed", "threshold-met"} or (hidden and result.box is Box.PASSED):
        found.append(f"nothing said about {hidden}")
    return found


@pytest.mark.parametrize("facts", [facts_of_tests(), facts_of_coverage()])
def test_every_result_github_shows_is_said_or_explained(facts: list[Any]) -> None:
    """For one job: the box and the words fit what the list of checks shows."""
    wrong = []
    for fact in facts:
        one = results.decide([fact])
        text = one.headline.lower()
        red = one.state in REDS
        true = {
            None: "github" not in text,
            Job.SUCCESS: one.box is not Box.FAILED
            and ("as passed" in text) == (red or one.state == "not-finished"),
            Job.FAILURE: one.box is Box.FAILED
            or "as failed" in text
            or one.state == "not-finished",
            Job.CANCELLED: "cancelled" in text and one.box is not Box.PASSED,
            Job.SKIPPED: "skipped" in text and one.box in (Box.ATTENTION, Box.NOTE),
            Job.TIMED_OUT: ("timed out" in text or "out of time" in text)
            and one.box is not Box.PASSED,
        }[fact.job]
        if not true:
            wrong.append(f"{fact.job}: {one}")
    assert_that(wrong).is_empty()


@pytest.mark.parametrize("facts", [facts_of_tests(), facts_of_coverage()])
def test_several_jobs_say_what_is_true_of_each(facts: list[Any]) -> None:
    """Every pair: the strongest box, true numbers, and nothing hidden."""
    known = [(fact, results.decide([fact])) for fact in facts]
    wrong = []
    for (first, one), (second, two) in product(known, repeat=2):
        result = results.decide([first, second])
        strongest = min(one.box, two.box, key=STRENGTH.index)
        if result.box is not strongest:
            wrong.append(f"{result}: the strongest is {strongest}")
        found = problems([first, second], result, [one, two])
        wrong += [f"{first.job}, {second.job}, {result}: {why}" for why in found]
    assert_that(wrong[:5]).described_as(f"{len(wrong)} wrong").is_empty()


@pytest.mark.parametrize("overall", list(Job))
def test_the_one_word_for_all_jobs_is_said_or_explained(overall: Any) -> None:
    """Every pair of records whose own jobs are not known."""
    facts = [fact for fact in facts_of_tests() if fact.job is None]
    wrong = []
    for pair in product(facts, repeat=2):
        result = results.decide(pair, overall=overall)
        states = [results.decide([fact]).state for fact in pair]
        text = result.headline.lower()
        explained = overall is Job.SUCCESS and not REDS & set(states)
        explained |= overall is Job.FAILURE and bool(REDS & set(states))
        if not explained and SHOWN[overall] not in text:
            wrong.append(f"{states}: {result}")
        green = overall in (Job.SUCCESS, Job.SKIPPED)
        if result.box in ((Box.FAILED,) if green else (Box.PASSED, Box.NOTE)):
            wrong.append(f"{states}: wrong box in {result}")
    assert_that(wrong[:5]).described_as(f"{len(wrong)} wrong").is_empty()


SINGLE = {
    r"(\d+) tests? failed": "failed",
    r"(\d+) tests? passed (?:only )?on a retry": "flaky",
    r"(\d+) expected failures?": "expected_failures",
    r"(\d+) tests? expected to fail passed": "unexpected_passes",
    r"(\d+) with another outcome": "other",
    r"(\d+) skipped": "skipped",
}


def test_every_number_of_one_job_is_its_fact() -> None:
    """Each count has its own number, so a mixed-up one is seen."""
    wrong = []
    for fact in [*facts_of_tests(), *facts_of_coverage()]:
        text = results.decide([fact]).headline
        rest = re.sub(r"(threshold|coverage)( of)? [0-9.]+%", "", text)
        rest = rest.replace("1 error outside a test", "").replace("exit code 3", "")
        for pattern, name in SINGLE.items():
            for number in re.findall(pattern, rest):
                if int(number) != getattr(counts(fact), name):
                    wrong.append(f"{name}: {text}")
            rest = re.sub(pattern, "", rest)
        if re.search(r"\d", rest):
            wrong.append(f"unknown number: {text}")
    assert_that(wrong).is_empty()


BROKEN = (STATE.PARTIAL, STATE.MISSING, STATE.UNREADABLE)


def retried(tests: Any) -> int | None:
    """Return how many tests of a shard were flaky; where none was found, 0."""
    if tests.counts is None:
        return 0 if tests.state is STATE.NONE_FOUND else None
    flaky: int | None = tests.counts.flaky
    return flaky


def broken_rules(parts: list[Any], whole: Any, choice: str | None) -> list[str]:
    """Name every way in which the whole looks better than its shards."""
    gone = len(parts) < 2
    codes = {one.exit_code for one in parts}
    boxes = {results.decide([Fact(record=one)]).box for one in parts}
    broken = gone or any(one.tests.state in BROKEN for one in parts)
    flaky = [retried(one.tests) for one in parts]
    total = sum(value or 0 for value in flaky)
    counted = whole.tests.counts is not None
    none = counted and not broken and None not in flaky and not total
    met = choice == "fail" and str(whole.tests.flaky_tests.verdict) == "met"
    code = 3 if 3 in codes else 0 if codes == {0} and not gone else None
    rules = {
        "red": Box.FAILED not in boxes
        or results.decide([Fact(record=whole)]).box is Box.FAILED,
        "gap": broken == (whole.tests.state in BROKEN),
        "exit code": whole.exit_code == code,
        "flaky": retried(whole.tests) == (total or (0 if none else None))
        or not counted,
        "verdict": choice != "fail" or met == none,
        "valid": codec.loads(codec.dumps(whole)) == whole,
    }
    return [name for name, holds in rules.items() if not holds]


@pytest.mark.parametrize("choice", [None, "pass", "fail"])
def test_the_tests_of_shards_never_get_better_by_joining(choice: str | None) -> None:
    """The worst and the unknown win: 0 and "met" need the word of every shard."""
    wrong = []
    for names in [*product(PARTS, repeat=2), *((name,) for name in PARTS)]:
        tests = [PARTS[name] for name in names]
        if choice:
            tests = [sample.flaky_rule(one, choice) for one in tests]
        for codes in product((None, 0, 3), repeat=len(tests)):
            parts = [
                part(str(index), one, exit_code=code)
                for index, (one, code) in enumerate(zip(tests, codes, strict=True), 1)
            ]
            found = broken_rules(parts, merge.shards(parts), choice)
            wrong += [f"{names} {codes}: {why}" for why in found]
    assert_that(wrong[:8]).described_as(f"{len(wrong)} wrong").is_empty()


def state_of_all(kinds: tuple[str, ...], merged: bool) -> str:
    """Say what the coverage of two shards is; one kind means one is missing."""
    present, gone = set(kinds), len(kinds) < 2
    if "unreadable" in present:
        return "unreadable"
    if present == {"not-requested"}:
        return ("missing" if gone else "measured") if merged else "not-requested"
    if gone or present & {"missing", "not-requested"}:
        return "missing"
    if merged:
        return "measured"
    return "missing" if "measured" in present else "nothing-to-measure"


def covered(kind: str, judged: bool) -> Any:
    """Return the coverage of one shard."""
    found = sample.coverage(**HALF) if kind == "measured" else no_figure(kind)
    return found.judged({declare.MetricName.LINES: "80"}) if judged else found


def test_the_coverage_of_shards_never_gets_better_by_joining() -> None:
    """A merged figure counts only when every shard gave its part."""
    kinds = ("not-requested", "measured", "nothing-to-measure", "missing", "unreadable")
    figure = sample.coverage(lines=measured.Metric(covered=9, total=10))
    wrong = []
    for names in [*product(kinds, repeat=2), *((kind,) for kind in kinds)]:
        for judged, merged in product((False, True), (None, figure)):
            parts = [
                part(str(index), sample.counted(1), coverage=covered(kind, judged))
                for index, kind in enumerate(names, 1)
            ]
            joined = merge.shards(parts, coverage=merged).coverage
            want = state_of_all(names, merged is not None)
            verdicts = [str(item.verdict) for item in joined.thresholds]
            fine = ["met" if want == "measured" else "not-measured"] if judged else []
            if str(joined.state) != want or verdicts != fine:
                wrong.append(f"{names}, {judged}, {bool(merged)}: {joined}")
    assert_that(wrong[:5]).described_as(f"{len(wrong)} wrong").is_empty()


@pytest.mark.parametrize("about", ["thresholds", "more", "on_empty", "flaky"])
def test_shards_with_other_choices_are_refused(about: str) -> None:
    """The caller gives every shard the same, so a difference is a mistake."""
    lines = declare.MetricName.LINES
    branches = declare.MetricName.BRANCHES
    figure = sample.coverage(**HALF)
    tests = sample.counted(1, flaky=0)
    plain = part("1", tests, coverage=figure.judged({lines: "80"}))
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
        merge.shards(
            [plain, replace(replace(plain, leg=part("2", tests).leg), **other)]
        )
