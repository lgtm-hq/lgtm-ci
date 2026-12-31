# SPDX-License-Identifier: MIT
"""The laws of docs/contract/results-v2-rules.md, worked out from a record (#2123).

Nothing here uses ``results.py``, ``table.py`` or ``merge.py``: what a headline must
say is told from the record and from how GitHub shows the job, and then compared
with the sentence that was written.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from functools import cached_property, lru_cache
from itertools import product
from typing import Any

import report_build as sample
from report_build import declare, measured, model, tested

RED, YELLOW, GREEN, BLUE = "failed", "attention", "passed", "note"
ORDER = (RED, YELLOW, GREEN, BLUE)
SHOWN = {
    "success": "passed",
    "failure": "failed",
    "cancelled": "cancelled",
    "skipped": "skipped",
    "timed_out": "timed out",
}
PASSES = ("success", "skipped")
STOPS = ("cancelled", "timed_out")
# What a file leaves out and a reader must know beside the result, because "passed"
# means less then. Everything else it leaves out is a detail.
CHANGES = {"skipped", "flaky", "load-errors", "uncaught-errors"}
#: The exit code tells whether there was one; without it nobody knows.
TOLD_BY_CODE = {"load-errors", "uncaught-errors"}
QUIET = tuple(gap for gap in declare.Unreported if str(gap) not in CHANGES)


@dataclass(eq=False)
class One:
    """A record, if there is one, and GitHub's word for its job, if known."""

    record: Any = None
    job: str | None = None
    maybe: bool = False  # one word for all jobs says that one was stopped

    @property
    def stopped(self) -> bool:
        """Tell whether GitHub ended the job by stopping its processes, or may have."""
        return self.job in STOPS or (self.job is None and self.maybe)

    @cached_property
    def facts(self) -> dict[str, str]:
        """Return what is true of the job; every pair asks for it again."""
        return worked_out(self)


def facts(one: One) -> dict[str, str]:
    """Return what is true of one job and how strong it is; "" changes no box."""
    return one.facts


def worked_out(one: One) -> dict[str, str]:
    """Work out from the record and GitHub's word what is true of a job."""
    found: dict[str, str] = {}
    if one.job in ("cancelled", "timed_out", "skipped"):
        found[one.job] = BLUE if one.job == "skipped" else YELLOW
    if one.record is None:
        return found or {"no report": YELLOW}
    known = facts_of_tests(one.record) | facts_of_the_rest(one.record, one.stopped)
    found |= {name: box for name, (true, box) in known.items() if true}
    if one.job == "failure" and not explains(found):
        found["outside"] = RED  # GitHub is red, and nothing says why
    return found


def broke_off(record: Any) -> bool:
    """Tell whether a step before the tests failed; nothing else proves it."""
    step = record.failed_step
    before = step is not None and str(step.phase) == "before-tests"
    return record.tests.state == "missing" and before


def loud(record: Any) -> set[str]:
    """Return what the tool's file leaves out and must stand beside the result."""
    gaps = CHANGES.intersection(map(str, record.tests.unreported))
    return gaps if record.exit_code is None else gaps - TOLD_BY_CODE


def facts_of_tests(record: Any) -> dict[str, tuple[bool, str]]:
    """Return what can be true of the tests, and whether it is."""
    tests, state = record.tests, str(record.tests.state)
    counts = tests.counts or tested.Counts(passed=0, failed=0, skipped=0)
    bad = bool(counts.failed or tests.errors)
    fine_ones = counts.passed + (counts.flaky or 0) + (counts.unexpected_passes or 0)
    blocks = tests.flaky_tests is not None and tests.flaky_tests.choice == "fail"
    counted, unfinished = state == "counted", broke_off(record)
    undetected = counted and blocks and counts.flaky is None
    return {
        "failed": (bad, RED),
        "blocked": (bool(counts.flaky) and blocks, RED),
        "unreadable": (state == "unreadable", YELLOW),
        "unfinished": (unfinished, YELLOW),
        "no report": (state == "missing" and not unfinished, YELLOW),
        "partial": (state == "partial", YELLOW),
        "no tests": (state == "none-found" and not bad, YELLOW),
        "none passed": (counted and not bad and not fine_ones, YELLOW),
        "retried": (bool(counts.flaky) and not blocks, ""),
        "undetected": (undetected, ""),
        "unsaid": (
            bool(loud(record) - ({"flaky"} if undetected else set())),
            "",
        ),
        "surprising": (bool(counts.unexpected_passes), ""),
        "other": (bool(counts.other), ""),
        "expected": (bool(counts.expected_failures) and (bad or bool(fine_ones)), ""),
        "none ran": (unfinished, ""),
        "untold": (state == "untold", BLUE),
    }


def facts_of_the_rest(record: Any, stopped: bool) -> dict[str, tuple[bool, str]]:
    """Return what can be true of the coverage and of how the run ended."""
    tests, state = record.tests, str(record.coverage.state)
    failed = bool((tests.counts and tests.counts.failed) or tests.errors)
    explained = failed  # in every state of the results
    dark = tests.state in ("missing", "unreadable")
    ended = bool(record.failed_step or (record.exit_code and not explained))
    verdicts = {str(item.verdict) for item in record.coverage.thresholds}
    # A run that broke off never came to its coverage.
    came = not broke_off(record)
    unmet = "missed" in verdicts or ("not-measured" in verdicts and came)
    alone = tests.state == "not-a-test-job"
    # A threshold was really judged when it was missed on complete results.
    judged = "missed" in verdicts and not dark and tests.state != "partial"
    return {
        "limit": (unmet, RED if judged or not stopped else ""),
        "outside": (ended and not dark and not stopped, RED),
        "no figures": (state == "unreadable", YELLOW),
        "no coverage": (state == "missing" and came, YELLOW),
        "no code": (state == "nothing-to-measure", YELLOW if alone else ""),
        "no limit": ("skipped-by-choice" in verdicts, ""),
        "met": (verdicts == {"met"} and not alone, ""),
        "broke": (
            (dark or stopped)
            and bool(
                (record.exit_code and not explained) or (record.failed_step and came)
            ),
            "",
        ),
    }


def explains(found: dict[str, str]) -> bool:
    """Tell whether facts of a job say why GitHub shows it as failed."""
    gaps = {
        "unreadable",
        "unfinished",
        "no report",
        "partial",
        "no figures",
        "no coverage",
    }
    return RED in found.values() or bool(gaps & set(found))


def good(one: One) -> str | None:
    """Return the good result a record holds, whatever GitHub shows."""
    if one.record is None:
        return None
    tests, coverage = one.record.tests, one.record.coverage
    counts, verdicts = tests.counts, [str(t.verdict) for t in coverage.thresholds]
    if tests.state == "counted" and not counts.failed and not tests.errors:
        passed = counts.passed or counts.flaky or counts.unexpected_passes
        return "well" if passed else None
    if tests.state == "not-a-test-job" and coverage.state == "measured":
        if not verdicts:
            return "measured"
        return "enough" if set(verdicts) == {"met"} else None
    return None


def fine(ones: Sequence[One]) -> bool:
    """Tell whether no job has a failure or a gap; only then a good result is said."""
    return not {RED, YELLOW} & {box for one in ones for box in facts(one).values()}


def box_of(one: One) -> str:
    """Return the box of one job: that of its strongest fact."""
    boxes = {box for box in facts(one).values() if box}
    if RED in boxes:
        return YELLOW if one.job in PASSES else RED
    if boxes:
        return YELLOW if YELLOW in boxes else BLUE
    judged = (
        one.record.tests.state != "not-a-test-job" or one.record.coverage.thresholds
    )
    return GREEN if judged else BLUE


def contradicted(one: One) -> str | None:
    """Return GitHub's word when no fact of the job says or explains it."""
    found = facts(one)
    failed = RED in found.values() or "unfinished" in found
    if one.job == "success" and failed:
        return "passed"
    return "failed" if one.job == "failure" and not failed else None


def expected_box(ones: Sequence[One], overall: str | None) -> str:
    """Return the box of several jobs: the strongest, and GitHub's word for all."""
    box = min(map(box_of, ones), key=ORDER.index)
    if overall == "failure" and not told(ones, overall):
        gaps = [one for one in ones if one.job is None and explains(facts(one))]
        return box if gaps else RED
    if overall in ("cancelled", "timed_out") and not told(ones, overall):
        return min(box, YELLOW, key=ORDER.index)
    return box


def told(ones: Sequence[One], overall: str) -> bool:
    """Tell whether single jobs already show the one word GitHub has for all."""
    if any(one.job == overall for one in ones):
        return True
    unknown = [facts(one) for one in ones if one.job is None]
    return overall == "failure" and any(
        RED in found.values() or "unfinished" in found for found in unknown
    )


# --- reading sentences ------------------------------------------------------------
# How each fact is said: for one job, and the words before "in 1 of 2 jobs".
ALONE = {
    "cancelled": r"the job was cancelled|GitHub shows the job as cancelled",
    "timed_out": r"the job ran out of time|GitHub shows the job as timed out",
    "skipped": r"the job was skipped|GitHub shows the job as skipped",
    "failed": r"\d+ tests? failed|\d+ errors? outside a test",
    "blocked": r"on a retry, which counts as a failure here",
    "limit": r"is below the threshold of|was not measured \(threshold",
    "outside": r"the step “.+” failed|ended with exit code|the job failed",
    "unreadable": r"the test report could not be read",
    "unfinished": r"the run did not finish",
    "no report": r"there is no test report",
    "partial": r"the results are incomplete",
    "no figures": r"the coverage report could not be read",
    "no coverage": r"there is no coverage report",
    "no tests": r"no tests were found",
    "none passed": r"no test passed",
    "no code": r"there was no code to measure",
    "retried": r"passed on a retry(?!, which counts)",
    "undetected": r"flaky tests cannot be detected",
    "unsaid": r"sample does not say wh",
    "surprising": r"expected to fail passed",
    "other": r"with another outcome",
    "no limit": r"the coverage threshold was skipped, as configured",
    "expected": r"· \d+ expected failures?",
    "none ran": r"no test ran",
    "untold": r"left no report to count",
    "met": r"· coverage threshold met",
    "broke": r"the step “.+” failed|ended with exit code",
}
# The tables of the report show these; a headline for several jobs leaves them out.
ONLY_ALONE = {"expected", "none ran", "met", "broke"}
AMONG = {
    "cancelled": "cancelled",
    "timed_out": "ran out of time",
    "skipped": "skipped",
    "failed": "(?:tests )?failed",
    "blocked": "blocked by flaky tests",
    "limit": "coverage threshold not met",
    "outside": "failed outside the tests",
    "unreadable": "unreadable test report",
    "unfinished": "did not finish",
    "no report": "no test report",
    "partial": "incomplete(?: results)?",
    "no figures": "unreadable coverage report",
    "no coverage": "no coverage report",
    "no tests": "no tests found",
    "none passed": "no test passed",
    "no code": "no code to measure",
    "retried": "tests passed on a retry",
    "undetected": "flaky tests cannot be detected",
    "unsaid": "the tool leaves out some results",
    "surprising": "tests expected to fail passed",
    "other": "tests with another outcome",
    "no limit": "coverage threshold skipped, as configured,",
    "untold": "no report of single tests",
}
# The good results: how each is said alone, and among several jobs.
WELL = {
    "all tests passed": "well",
    "no test failed": "well",
    "coverage threshold met": "enough",
    "coverage measured; this job runs no tests": "measured",
}
GOOD = {
    "tests passed": "well",
    "no test failed": "well",
    "coverage threshold met": "enough",
    "coverage measured": "measured",
}
WHERE = re.compile(
    r"^(?P<what>.+?) (?:in|on) (?:(?P<two>both|either)|(?:all|any of the) (?P<all>\d+)|"
    r"(?P<some>\d+) of (?P<of>\d+)) \w+(?P<rest>, .*)?$"
)
SHOWS = re.compile(r"GitHub shows (that job|them|\d+ of them) as (passed|failed)")
AT_LEAST = "GitHub shows at least one job as "


@lru_cache(maxsize=None)
def names_of(what: str) -> list[str]:
    """Return the fact that words for several jobs stand for, if any."""
    return [key for key, words in AMONG.items() if re.fullmatch(words, what)]


def said_alone(text: str) -> set[str]:
    """Return the facts a headline for one job names."""
    return {
        name for name, words in ALONE.items() if re.search(words, text, re.IGNORECASE)
    }


def wrong_alone(one: One, headline: str, box: str) -> Iterator[str]:
    """Compare the result of one job with the laws."""
    found, said = facts(one), said_alone(headline)
    if box != box_of(one):
        yield f"box {box}, not {box_of(one)}"
    # One and the same sentence: with a test report it is a failure of its own.
    said -= {"outside"} if "broke" in found else {"broke"}
    if good(one) == "enough":
        said -= {"met"}  # the good result of a job without tests, judged below
    if said != set(found):
        yield f"said {sorted(said)}, true is {sorted(found)}"
    word = contradicted(one)
    shown = re.findall(r"GitHub shows the job as (passed|failed)", headline)
    if shown != ([word] if word else []):
        yield f"GitHub: said {shown}, true is {word}"
    yield from wrong_numbers(one, headline)
    yield from wrong_good(one, headline)
    parts = headline.split(" · ")
    twice = any(len(re.findall(words, headline)) > 1 for words in NUMBERS.values())
    if twice or len({part.lower() for part in parts}) < len(parts):
        yield "something is said twice"


def wrong_good(one: One, headline: str) -> Iterator[str]:
    """A good result is said exactly when it is true and nothing stands against it."""
    parts = headline.lower().split(" · ")
    names = [WELL[part] for part in parts if part in WELL]
    if "met" in facts(one):
        names = [name for name in names if name != "enough"]  # a job with tests
    want = [good(one)] if good(one) and fine([one]) else []
    if names != want:
        yield f"good results {names}, true is {want}"
    other = bool(
        one.record and one.record.tests.counts and one.record.tests.counts.other
    )
    for words, true in (("all tests passed", not other), ("no test failed", other)):
        if words in headline.lower() and not (good(one) == "well" and true):
            yield f"{words!r} is not true"


NUMBERS = {
    "failed": r"(\d+) tests? failed",
    "flaky": r"(\d+) tests? passed (?:only )?on a retry",
    "expected_failures": r"(\d+) expected failures?",
    "unexpected_passes": r"(\d+) tests? expected to fail passed",
    "other": r"(\d+) with another outcome",
    "skipped": r"(\d+) skipped",
}


def wrong_numbers(one: One, headline: str) -> Iterator[str]:
    """Compare every number with its fact; each fact has a number of its own."""
    rest = re.sub(
        r"(?:threshold|coverage)(?: of)? [0-9.]+%|exit code [23]", "", headline
    )
    counts = one.record.tests.counts if one.record else None
    errors = one.record.tests.errors if one.record else None
    outside = len(errors.tests) + errors.omitted if errors else 0
    rest = re.sub(rf"\b{outside} errors? outside a test", "", rest)
    for name, words in NUMBERS.items():
        for number in re.findall(words, rest):
            if int(number) != getattr(counts, name, None):
                yield f"{number} is not the number of {name}"
        rest = re.sub(words, "", rest)
    if re.search(r"\d", rest):
        yield f"a number without a fact in {rest!r}"


def wrong_start(headline: str, box: str) -> Iterator[str]:
    """A green headline begins with the good result."""
    start = WHERE.match(headline.split(" · ")[0])
    if box == "passed" and not (start and start["what"].lower() in GOOD):
        yield f"a green box does not begin with the good result: {headline}"


def wrong_among(
    ones: Sequence[One], overall: str | None, headline: str, box: str
) -> Iterator[str]:
    """Compare the result of several jobs with the laws."""
    if overall in PASSES:
        ones = [One(one.record, one.job or overall) for one in ones]
    if overall in STOPS:
        ones = [One(one.record, one.job, maybe=True) for one in ones]
    if box != expected_box(ones, overall):
        yield f"box {box}, not {expected_box(ones, overall)}"
    yield from wrong_start(headline, box)
    parts = headline.split(" · ")
    same = [part for part in parts if part.startswith("the same ")]
    words = [part.removeprefix(AT_LEAST) for part in parts if part.startswith(AT_LEAST)]
    if same != ([same_failures(ones)] if same_failures(ones) else []):
        yield f"said {same}, true is {same_failures(ones)}"
    untold = overall and overall not in PASSES and not told(ones, overall)
    if words != ([SHOWN[overall]] if overall and untold else []):
        yield f"GitHub for all: said {words}, true is {overall if untold else None}"
    seen: list[str] = []
    for part in parts:
        if part not in same and not part.startswith(AT_LEAST):
            yield from wrong_sentence(ones, part, seen)
    true = {name for one in ones for name in facts(one)} - ONLY_ALONE
    if fine(ones):
        true |= {name for name in map(good, ones) if name}
    if sorted(seen) != sorted(true):
        yield f"said {sorted(seen)}, true is {sorted(true)}"


def wrong_sentence(ones: Sequence[One], part: str, seen: list[str]) -> Iterator[str]:
    """Ask of one sentence which jobs it is true of, and whether it says so."""
    match = WHERE.match(part)
    what = match["what"].lower() if match else ""
    name = next(iter(names_of(what)), None) or GOOD.get(what)
    if match is None or name is None:
        yield f"unknown words: {part}"
        return
    seen.append(name)
    count = int(match["all"] or match["some"] or 2)
    own = [one for one in ones if name in facts(one) or name == good(one)]
    if count != len(own) or int(match["of"] or count) != len(ones):
        yield f"{part}: true of {len(own)} of {len(ones)}"
    yield from wrong_words(own, what, len(ones))
    yield from wrong_github(own, name, count, match["rest"] or "", part)


def wrong_words(own: Sequence[One], what: str, total: int) -> Iterator[str]:
    """Compare the exact words with every job they speak of."""
    counts = [one.record.tests.counts if one.record else None for one in own]
    if what in ("tests failed", "failed"):
        tests = all(count and count.failed for count in counts) and len(own) < total
        if (what == "tests failed") is not tests:
            yield f"{what!r} is not exact"
    if what in ("tests passed", "no test failed"):
        other = any(count and count.other for count in counts)
        if (what == "no test failed") is not other:
            yield f"{what!r} is not exact"


def same_failures(ones: Sequence[One]) -> str | None:
    """Say that every job failed with the same tests, when all of that is known."""
    names = set()
    for one in ones:
        tests = one.record.tests if one.record else None
        if tests is None or tests.state != "counted" or tests.errors:
            return None
        failed = tests.failed
        if failed is None or failed.omitted or any("id" in t.cut for t in failed.tests):
            return None
        names.add(tuple(sorted(test.id for test in failed.tests)))
    if len(names) != 1:
        return None
    number = len(names.pop())
    return f"the same {'test' if number == 1 else f'{number} tests'} everywhere"


def wrong_github(
    own: Sequence[One], name: str, count: int, rest: str, part: str
) -> Iterator[str]:
    """Compare what a sentence says about GitHub with the jobs it speaks of."""
    said = {}
    for who, word in SHOWS.findall(rest):
        said[word] = {"that job": 1, "them": count}.get(who) or int(who.split()[0])
    # One job that needs the word is enough to say it. The number is that of all
    # jobs of the sentence GitHub shows so.
    gap = name in ("unreadable", "no report", "partial", "no figures", "no coverage")
    red = name == "unfinished" or any(facts(one).get(name) == RED for one in own)
    needed = {word for word in map(contradicted, own) if word}
    needed &= {"passed"} if red else {"failed"} if gap else set()
    want = {
        word: sum(SHOWN.get(one.job or "") == word for one in own) for word in needed
    }
    if said != want:
        yield f"{part}: GitHub shows {want}"


# --- every record -------------------------------------------------------------------
LINES = declare.MetricName.LINES
STEPS = tuple(
    model.FailedStep(name="Lint", exit_code=2, phase=declare.Phase(phase))
    for phase in ("before-tests", "tests", "after-tests")
)


QUIET_STATES = ("none-found", "not-a-test-job", "untold")


def all_tests() -> dict[str, Any]:
    """Return the tests of a job in every state, with every kind of count."""
    error = tested.Errors(tests=(tested.Entry(id="a.py"),), omitted=0, counted=0)
    found: dict[str, Any] = {}
    for name in (*QUIET_STATES, "partial", "missing", "unreadable"):
        open_state = name not in QUIET_STATES
        found[name] = sample.without_counts(name, "why" if open_state else None)
    found["error"] = replace(found["none-found"], errors=error)
    rest: dict[str, dict[str, int]] = {
        "good": {"passed": 31, "skipped": 11},
        "none good": {"skipped": 11, "expected_failures": 17},
        "odd": {"passed": 31, "other": 19, "unexpected_passes": 13},
        "only odd": {"other": 19},
    }
    for (name, counts), failed in product(rest.items(), (0, 5)):
        for flaky, choice in product((None, 0, 7), (None, "pass", "fail")):
            more = {} if flaky is None else {"flaky": flaky}
            tests = sample.counted(failed=failed, **counts, **more)
            tests = sample.flaky_rule(tests, choice) if choice else tests
            found[f"{name}, {failed} failed, {flaky} flaky, {choice}"] = tests
    gaps = tuple(declare.Unreported)
    for failed, choice in product((0, 5), (None, "pass", "fail")):
        silent = found[f"good, {failed} failed, None flaky, {choice}"]
        for some in (gaps[:1], gaps, (declare.Unreported.FLAKY,), QUIET):
            name = f"good, {failed} failed, {choice}, unsaid {len(some)} {some[0]}"
            found[name] = replace(silent, unreported=some)
        # The tool does not tell skipped tests, so their number is not known.
        name = f"good, {failed} failed, {choice}, skipped unknown"
        found[name] = replace(
            silent, counts=replace(silent.counts, skipped=None), unreported=gaps[:1]
        )
    partial = found["good, 5 failed, None flaky, None"]
    found["partial, failed"] = replace(
        partial, state=declare.TestsState.PARTIAL, reason="why"
    )
    return found


def all_coverage() -> dict[str, Any]:
    """Return coverage in every state with every verdict it can have."""
    figure = sample.coverage(lines=measured.Metric(covered=1, total=2))
    found = {"not-requested": sample.NO_COVERAGE, "measured": figure}
    found |= {
        "met": figure.judged({LINES: "50"}),
        "missed": figure.judged({LINES: "51"}),
    }
    for name in ("missing", "unreadable", "nothing-to-measure"):
        plain = measured.Coverage(state=declare.CoverageState(name), reason="why")
        found |= {name: plain, f"{name}, judged": plain.judged({LINES: "80"})}
    skipped = replace(
        found["nothing-to-measure"], on_empty=declare.OnEmpty.NOT_APPLICABLE
    )
    return found | {"skipped": skipped.judged({LINES: "80"})}


def records(tests: Iterable[Any], coverage: Iterable[Any], ends: Iterable[Any]) -> Any:
    """Return every record made of these parts; ends are exit codes and steps."""
    for one, two, (code, step) in product(tests, coverage, ends):
        if one.state == "not-a-test-job" and two.state == "not-requested":
            continue  # a job with nothing to report cannot have a record
        yield sample.record(one, coverage=two, exit_code=code, failed_step=step)
